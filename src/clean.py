"""Clean step: raw (all TEXT) -> staging (typed, validated, standardised).

What this step does
-------------------
1. Types every column; values that cannot be parsed are REJECTED (written to
   audit.rejected_records with the rule that failed), never silently coerced.
2. Applies record-level business rules (ranges, allowed values, formulas).
3. Rejections cascade: a rejected customer rejects its orders; a rejected order
   or product line rejects the whole order with all its lines, so headers and
   lines always stay consistent.
4. Standardises: trims text, blank -> NULL, drops source fields proven stale
   (DQ-02), derives delivery status from days (DQ-07), adds DQ flags.
5. DQ-01: for the orders whose lines do not sum to the header, allocates the header
   amounts to the lines in proportion to each line's share of source net sales, in
   whole cents; reconciled orders keep their source line values. Net and profit are
   derived per line. Lines sum exactly to the header for every order.
6. Replaces the staging tables in ONE transaction (full refresh): a failure
   leaves the previous staging data untouched, and a rerun gives identical results.

Usage:  python -m src.clean
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sqlalchemy.engine import Connection

from src.audit import tracked_run, write_rejects
from src.config import PROJECT_ROOT
from src.utils import get_engine, get_logger

log = get_logger("clean")

ORDER_STATUSES = {"Completed", "Returned", "Cancelled", "Pending"}
PAYMENT_STATUSES = {"Paid", "Pending", "Failed", "Refunded"}
RECOGNISED_STATUS = "Completed"          # business rule: revenue = Completed orders only
RECONCILE_TOLERANCE = 0.05               # header vs sum(lines), in currency units
MONEY_COLUMNS = ["gross_sales", "discount_amount", "tax_amount", "shipping_cost", "net_sales", "product_cost"]
COMPONENT_COLUMNS = ["gross_sales", "discount_amount", "tax_amount", "shipping_cost", "product_cost"]  # net/profit derived

# Source fields deliberately NOT carried into staging (see docs/data_quality_report.md)
DROPPED_ORDER_FIELDS = {
    "customer_order_count": "DQ-02 stale: overstated on 37.85% of rows; recomputed in the warehouse",
    "customer_lifetime_value": "DQ-02 stale: overstated on 37.85% of rows; recomputed in the warehouse",
    "is_repeat_customer": "DQ-02 stale: wrong on 17.79% of rows; recomputed in the warehouse",
    "customer_type": "DQ-09 derived label built on stale counts",
    "profit_margin_percentage": "derived (profit / net_sales); recomputed in the warehouse",
    "return_status": "redundant with order_status = 'Returned' (checked by DQ rule)",
    "customer_name, customer_age, gender, customer_segment, customer_city, customer_state, "
    "customer_country, region, customer_postal_code":
        "duplicates of customer_master (0 differences); taken from staging.customers",
}


@dataclass
class Rejects:
    """Collects rejected rows from all rules."""
    frames: list[pd.DataFrame] = field(default_factory=list)

    def add(self, df: pd.DataFrame, mask: pd.Series, table: str, key_col: str, rule_id: str, reason: str) -> pd.DataFrame:
        """Record rows where mask is True and return the remaining rows.
        A missing (NA) mask value means "rule not applicable", so the row is kept;
        rules that must catch missing values test for them explicitly."""
        mask = mask.astype("boolean").fillna(False).astype(bool)
        bad = df[mask]
        if not bad.empty:
            self.frames.append(pd.DataFrame({
                "source_table": table,
                "business_key": bad[key_col].astype(str).values,
                "rule_id": rule_id,
                "reason": reason,
                "record": bad.astype(object).where(bad.notna(), None).to_dict("records"),
            }))
            log.warning("%s: %d rows rejected by %s (%s)", table, len(bad), rule_id, reason)
        return df[~mask]

    def as_frame(self) -> pd.DataFrame:
        cols = ["source_table", "business_key", "rule_id", "reason", "record"]
        return pd.concat(self.frames, ignore_index=True) if self.frames else pd.DataFrame(columns=cols)


# ------------------------------------------------------------------ helpers
def standardise_text(df: pd.DataFrame) -> pd.DataFrame:
    """Trim whitespace, collapse inner runs of spaces, blank -> NULL (all object columns)."""
    out = df.copy()
    for col in out.columns:
        if out[col].dtype == object or pd.api.types.is_string_dtype(out[col]):
            s = out[col].astype("string").str.strip().str.replace(r"\s+", " ", regex=True)
            out[col] = s.mask(s == "")
    return out


def parse_numeric(df: pd.DataFrame, cols: list[str], table: str, key: str, rejects: Rejects,
                  required: bool = True) -> pd.DataFrame:
    """Convert columns to numbers; unparseable (or missing, if required) values are rejected."""
    out = df.copy()
    for col in cols:
        # float64 (NaN), not the nullable Float64 dtype: comparisons stay plain bool
        parsed = pd.to_numeric(out[col], errors="coerce").astype("float64")
        bad = parsed.isna() & (out[col].notna() if not required else True)
        out[col] = parsed
        out = rejects.add(out, bad, table, key, f"TYPE_{col.upper()}",
                          f"{col} is missing or not numeric")
    return out


def to_cents(values: pd.Series) -> np.ndarray:
    return np.rint(values.to_numpy(dtype="float64") * 100).astype("int64")


def allocate_cents(totals: np.ndarray, weights: np.ndarray, groups: np.ndarray) -> np.ndarray:
    """Split each group's total (integer cents, repeated on every row of the group)
    across its rows in proportion to `weights`, using the largest-remainder method.

    Guarantees: every result is an integer number of cents and, per group, the
    results sum EXACTLY to the total. Rows must be sorted by group.
    Groups whose weights sum to zero are split equally.
    """
    totals = np.asarray(totals, dtype="int64")
    weights = np.asarray(weights, dtype="float64")
    if (totals < 0).any():
        raise ValueError("allocate_cents expects non-negative totals")
    if (weights < 0).any():
        raise ValueError("allocate_cents expects non-negative weights")
    g = pd.Series(groups)
    wsum = pd.Series(weights).groupby(g).transform("sum").to_numpy()
    size = g.groupby(g).transform("size").to_numpy()
    share = np.where(wsum > 0, weights / np.where(wsum > 0, wsum, 1), 1.0 / size)
    exact = totals * share
    base = np.floor(exact).astype("int64")
    shortfall = totals - pd.Series(base).groupby(g).transform("sum").to_numpy()
    remainder = exact - base
    # rank remainders within the group, largest first; ties broken by row order
    order = pd.DataFrame({"g": groups, "r": -remainder, "pos": np.arange(len(groups))})
    rank = order.sort_values(["g", "r", "pos"]).groupby("g").cumcount()
    rank = rank.reindex(order.index).to_numpy()
    return base + (rank < shortfall).astype("int64")


# ------------------------------------------------------------------ cleaners
def clean_customers(raw: pd.DataFrame, rejects: Rejects) -> pd.DataFrame:
    t, k = "raw.customers", "customer_id"
    df = standardise_text(raw)
    df = rejects.add(df, df[k].isna(), t, k, "KEY_MISSING", "customer_id is missing")
    df = rejects.add(df, df[k].duplicated(keep="first"), t, k, "KEY_DUPLICATE", "duplicate customer_id")
    df = parse_numeric(df, ["customer_age", "customer_acquisition_cost"], t, k, rejects)
    df = rejects.add(df, ~df.customer_age.between(18, 100), t, k, "RANGE_AGE", "age outside 18-100")
    required = ["customer_name", "gender", "customer_segment", "customer_city",
                "customer_state", "customer_country", "region", "customer_postal_code"]
    df = rejects.add(df, df[required].isna().any(axis=1), t, k, "REQUIRED_MISSING",
                     "a required customer attribute is missing")
    return pd.DataFrame({
        "customer_id": df.customer_id,
        "customer_name": df.customer_name.str.title(),
        "customer_age": df.customer_age.astype("int64"),
        "gender": df.gender,
        "customer_segment": df.customer_segment,
        "city": df.customer_city,
        "state": df.customer_state,
        "country": df.customer_country,
        "country_region": df.region,
        "postal_code": df.customer_postal_code,       # kept as text: preserves leading zeros
        "acquisition_cost": df.customer_acquisition_cost.round(2),
    })


def clean_products(raw: pd.DataFrame, rejects: Rejects) -> pd.DataFrame:
    t, k = "raw.products", "product_id"
    df = standardise_text(raw)
    df = rejects.add(df, df[k].isna(), t, k, "KEY_MISSING", "product_id is missing")
    df = rejects.add(df, df[k].duplicated(keep="first"), t, k, "KEY_DUPLICATE", "duplicate product_id")
    df = parse_numeric(df, ["unit_price", "product_cost"], t, k, rejects)
    df = parse_numeric(df, ["product_rating"], t, k, rejects, required=False)
    df = rejects.add(df, df.unit_price <= 0, t, k, "RANGE_PRICE", "unit_price must be > 0")
    df = rejects.add(df, df.product_cost < 0, t, k, "RANGE_COST", "product_cost must be >= 0")
    df = rejects.add(df, df[["product_name", "product_category", "product_subcategory", "brand", "supplier"]]
                     .isna().any(axis=1), t, k, "REQUIRED_MISSING", "a required product attribute is missing")
    return pd.DataFrame({
        "product_id": df.product_id, "product_name": df.product_name,
        "category": df.product_category, "subcategory": df.product_subcategory,
        "brand": df.brand, "supplier": df.supplier,
        "list_price": df.unit_price.round(2), "unit_cost": df.product_cost.round(2),
        "product_rating": df.product_rating.round(1),
    })


def derive_delivery_status(days: pd.Series, estimate: pd.Series) -> pd.Series:
    """DQ-07: status from the numbers, not the source label (511 'Early' rows had days == estimate)."""
    status = np.select([days < estimate, days == estimate, days > estimate],
                       ["Early", "On Time", "Delayed"], default="")
    return pd.Series(status, index=days.index).replace("", pd.NA).where(days.notna() & estimate.notna())


def clean_orders(raw: pd.DataFrame, valid_customers: set[str], rejects: Rejects) -> pd.DataFrame:
    t, k = "raw.orders", "order_id"
    df = standardise_text(raw)
    df = rejects.add(df, df[k].isna(), t, k, "KEY_MISSING", "order_id is missing")
    df = rejects.add(df, df[k].duplicated(keep="first"), t, k, "KEY_DUPLICATE", "duplicate order_id")
    ts = pd.to_datetime(df.order_date + " " + df.order_time, format="%Y-%m-%d %H:%M:%S", errors="coerce")
    df = df.assign(order_ts=ts)
    df = rejects.add(df, df.order_ts.isna(), t, k, "TYPE_ORDER_TS", "order_date/order_time not a valid timestamp")
    df = rejects.add(df, df.order_ts > pd.Timestamp.now(), t, k, "RANGE_FUTURE_DATE", "order date is in the future")
    df = rejects.add(df, ~df.customer_id.isin(valid_customers), t, k, "FK_CUSTOMER",
                     "customer_id not found in a valid customer")
    df = rejects.add(df, ~df.order_status.isin(ORDER_STATUSES), t, k, "DOMAIN_ORDER_STATUS", "unknown order_status")
    df = rejects.add(df, ~df.payment_status.isin(PAYMENT_STATUSES), t, k, "DOMAIN_PAYMENT_STATUS", "unknown payment_status")
    df = parse_numeric(df, ["quantity", "loyalty_points_earned", "loyalty_points_redeemed"] + MONEY_COLUMNS + ["profit"],
                       t, k, rejects)
    df = parse_numeric(df, ["delivery_days", "estimated_delivery_days", "customer_rating"], t, k, rejects, required=False)
    for col in MONEY_COLUMNS:
        df[col] = df[col].round(2)
    df["profit"] = df["profit"].round(2)
    df = rejects.add(df, df.quantity <= 0, t, k, "RANGE_QUANTITY", "quantity must be > 0")
    df = rejects.add(df, (df[MONEY_COLUMNS] < 0).any(axis=1), t, k, "RANGE_MONEY", "negative money amount")
    df = rejects.add(df, df.discount_amount > df.gross_sales, t, k, "RULE_DISCOUNT_GT_GROSS", "discount exceeds gross sales")
    formula = (df.gross_sales - df.discount_amount + df.tax_amount + df.shipping_cost - df.net_sales).abs()
    df = rejects.add(df, formula > 0.02, t, k, "RULE_NET_FORMULA", "net != gross - discount + tax + shipping")
    profit_rule = (df.net_sales - df.shipping_cost - df.product_cost - df.profit).abs()
    df = rejects.add(df, profit_rule > 0.02, t, k, "RULE_PROFIT_FORMULA", "profit != net - shipping - cost")
    df = rejects.add(df, df.customer_rating.notna() & ~df.customer_rating.between(1, 5), t, k,
                     "RANGE_RATING", "rating outside 1-5")
    df = rejects.add(df, (df.delivery_days < 0) | (df.estimated_delivery_days < 0), t, k,
                     "RANGE_DELIVERY_DAYS", "negative delivery days")

    completed = df.order_status == RECOGNISED_STATUS
    return pd.DataFrame({
        "order_id": df.order_id,
        "order_ts": df.order_ts,
        "order_date": df.order_ts.dt.date,
        "customer_id": df.customer_id,
        "order_status": df.order_status,
        "payment_status": df.payment_status,
        "sales_channel": df.sales_channel,
        "payment_method": df.payment_method,
        "currency_label": df.currency,
        "shipping_method": df.shipping_method,
        "warehouse_code": df.warehouse,
        "marketing_channel": df.marketing_channel,
        "campaign_name": df.campaign_name,
        "coupon_code": df.coupon_code,
        "delivery_days": df.delivery_days.astype("Int64"),
        "estimated_delivery_days": df.estimated_delivery_days.astype("Int64"),
        "delivery_status_source": df.delivery_status,
        "delivery_status": derive_delivery_status(df.delivery_days, df.estimated_delivery_days),
        "return_reason": df.return_reason,
        "customer_rating": df.customer_rating.round(1),
        "review_sentiment": df.review_sentiment,
        "customer_review": df.customer_review,
        "loyalty_points_earned": df.loyalty_points_earned.astype("int64"),
        "loyalty_points_redeemed": df.loyalty_points_redeemed.astype("int64"),
        "quantity": df.quantity.astype("int64"),
        **{col: df[col] for col in MONEY_COLUMNS},
        "profit": df.profit,
        "is_revenue_recognised": completed,
        "has_status_conflict": (df.order_status == "Pending") & (df.payment_status == "Paid"),
    }).reset_index(drop=True)


def clean_order_items(raw: pd.DataFrame, orders: pd.DataFrame, valid_products: set[str],
                      rejects: Rejects) -> pd.DataFrame:
    t, k = "raw.order_items", "order_id"
    df = standardise_text(raw).sort_values("_row_num")
    df = rejects.add(df, df.order_id.isna() | df.product_id.isna(), t, k, "KEY_MISSING", "order_id or product_id missing")
    df = rejects.add(df, ~df.order_id.isin(orders.order_id), t, k, "FK_ORDER", "order not found among valid orders")
    df = rejects.add(df, ~df.product_id.isin(valid_products), t, k, "FK_PRODUCT", "product not found among valid products")
    df = parse_numeric(df, ["quantity", "unit_price", "discount_percentage", "profit"] + MONEY_COLUMNS, t, k, rejects)
    df = rejects.add(df, (df.quantity <= 0) | (df.unit_price <= 0), t, k, "RANGE_QTY_PRICE", "quantity and unit_price must be > 0")
    df = rejects.add(df, ~df.discount_percentage.between(0, 1), t, k, "RANGE_DISCOUNT_RATE", "discount rate outside 0-1")
    df = rejects.add(df, (df[MONEY_COLUMNS] < 0).any(axis=1), t, k, "RANGE_MONEY", "negative money amount")
    df = rejects.add(df, (df.quantity * df.unit_price - df.gross_sales).abs() > 0.02, t, k,
                     "RULE_GROSS_FORMULA", "gross != quantity x unit_price")
    # line_number: position of the line within its order, in source file order
    df["line_number"] = df.groupby("order_id").cumcount() + 1
    return df


def allocate_lines(lines: pd.DataFrame, orders: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """DQ-01: allocate header amounts to lines. Returns (items, per-order reconciliation info).
    `allocation_weight` records the line's share of source net sales (informational)."""
    lines = lines.sort_values(["order_id", "line_number"]).reset_index(drop=True)
    hdr = orders.set_index("order_id")
    src_net_sum = lines.groupby("order_id").net_sales.sum()
    info = pd.DataFrame({
        "line_count": lines.groupby("order_id").size(),
        "source_line_net_sales": src_net_sum.round(2),
    })
    info["is_header_reconciled"] = (hdr.loc[info.index, "net_sales"] - info.source_line_net_sales).abs() <= RECONCILE_TOLERANCE

    groups = lines.order_id.to_numpy()
    weights = lines.net_sales.to_numpy(dtype="float64")
    wsum = src_net_sum.reindex(lines.order_id).to_numpy()
    out = pd.DataFrame({
        "order_id": lines.order_id,
        "line_number": lines.line_number.astype("int64"),
        "product_id": lines.product_id,
        "quantity": lines.quantity.astype("int64"),
        "unit_price": lines.unit_price.round(2),
        "discount_rate": lines.discount_percentage.round(6),
        **{f"source_{c}": lines[c].round(2) for c in MONEY_COLUMNS + ["profit"]},
        "allocation_weight": np.round(np.where(wsum > 0, weights / np.where(wsum > 0, wsum, 1), 0), 8),
    })
    # Weights per component:
    #  * reconciled orders: the line's own source value for that component. The header
    #    equals the sum of the lines, so every line comes out exactly as in the source.
    #  * unreconciled orders (DQ-01): ONE weight per line for every component (its share
    #    of source net sales). Scaling all components of a line by the same factor keeps
    #    the line internally consistent (discount can never exceed gross). Allocating
    #    each component by its own share was tried first and produced 458 impossible
    #    lines (rule STG_RULE_09).
    # Net and profit are DERIVED per line, so the source formulas hold exactly on every
    # line and, because they hold exactly on every header, lines still sum to the header.
    reconciled_line = info.is_header_reconciled.reindex(lines.order_id).to_numpy()
    cents = {}
    for col in COMPONENT_COLUMNS:
        header_total = to_cents(hdr[col].reindex(lines.order_id))
        col_weights = np.where(reconciled_line, lines[col].to_numpy(dtype="float64"), weights)
        cents[col] = allocate_cents(header_total, col_weights, groups)
        out[col] = cents[col] / 100
    net = cents["gross_sales"] - cents["discount_amount"] + cents["tax_amount"] + cents["shipping_cost"]
    out["net_sales"] = net / 100
    out["profit"] = (net - cents["shipping_cost"] - cents["product_cost"]) / 100
    out["is_allocated"] = ~info.is_header_reconciled.reindex(lines.order_id).to_numpy()
    return out, info


def cascade_order_rejects(orders: pd.DataFrame, raw_items: pd.DataFrame, items: pd.DataFrame,
                          rejects: Rejects) -> tuple[pd.DataFrame, pd.DataFrame]:
    """An order that lost any line, or has no lines, is rejected entirely (header + lines)."""
    raw_counts = raw_items.groupby("order_id").size()
    kept_counts = items.groupby("order_id").size()
    incomplete = raw_counts.index[raw_counts.ne(kept_counts.reindex(raw_counts.index).fillna(0))]
    no_lines = orders.order_id[~orders.order_id.isin(raw_counts.index)]
    bad_orders = set(incomplete) | set(no_lines)
    orders = rejects.add(orders, orders.order_id.isin(bad_orders), "raw.orders", "order_id",
                         "CASCADE_INCOMPLETE_ORDER", "order has no lines or a line was rejected")
    items = rejects.add(items, items.order_id.isin(bad_orders), "raw.order_items", "order_id",
                        "CASCADE_INCOMPLETE_ORDER", "another line of this order was rejected")
    return orders, items


# ------------------------------------------------------------------ loading
def copy_frame(conn: Connection, df: pd.DataFrame, table: str) -> int:
    """Bulk-load a DataFrame with COPY (columns matched by name)."""
    buf = io.StringIO()
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_bool_dtype(out[col]):
            out[col] = out[col].map({True: "t", False: "f"})
    out.to_csv(buf, index=False, header=False, na_rep="")
    buf.seek(0)
    cols = ", ".join(f'"{c}"' for c in out.columns)
    with conn.connection.driver_connection.cursor() as cur:
        with cur.copy(f"COPY {table} ({cols}) FROM STDIN WITH (FORMAT csv, NULL '')") as copy:
            copy.write(buf.getvalue())
    return len(out)


def read_raw(conn: Connection, table: str) -> pd.DataFrame:
    df = pd.read_sql(f"SELECT * FROM raw.{table}", conn, dtype=str)
    df["_row_num"] = df["_row_num"].astype("int64")
    return df.drop(columns=["_source_file", "_file_sha256", "_loaded_at"])


def build_staging(raw: dict[str, pd.DataFrame]) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Pure transformation (no database): raw frames -> staging frames + rejects."""
    rejects = Rejects()
    customers = clean_customers(raw["customers"], rejects)
    products = clean_products(raw["products"], rejects)
    orders = clean_orders(raw["orders"], set(customers.customer_id), rejects)
    lines = clean_order_items(raw["order_items"], orders, set(products.product_id), rejects)
    orders, lines = cascade_order_rejects(orders, raw["order_items"], lines, rejects)
    items, info = allocate_lines(lines, orders)
    orders = orders.join(info, on="order_id")
    orders["line_count"] = orders.line_count.astype("int64")
    return {"customers": customers, "products": products, "orders": orders, "order_items": items}, rejects.as_frame()


def run() -> dict:
    engine = get_engine()
    with tracked_run(engine, "clean", log) as (run_id, summary):
        with engine.connect() as conn:
            raw = {t: read_raw(conn, t) for t in ("customers", "products", "orders", "order_items")}
        staging, rejects = build_staging(raw)
        ddl = (PROJECT_ROOT / "sql" / "02_staging_schema.sql").read_text(encoding="utf-8")
        with engine.begin() as conn:            # one transaction: all or nothing
            conn.exec_driver_sql(ddl)
            for table in ("customers", "products", "orders", "order_items"):   # parent tables first (FKs)
                n = copy_frame(conn, staging[table], f"staging.{table}")
                summary[f"staging.{table}"] = n
                log.info("staging.%-12s %9d rows (raw %d)", table, n, len(raw[table]))
            summary["rejected_rows"] = write_rejects(conn, run_id, rejects)
            conn.exec_driver_sql("ANALYZE staging.customers, staging.products, staging.orders, staging.order_items")
        summary["unreconciled_orders"] = int((~staging["orders"].is_header_reconciled).sum())
    return summary


if __name__ == "__main__":
    run()
