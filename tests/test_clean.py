"""Tests for src/clean.py: allocation maths, cleaning rules and rejection cascade.
Unit tests use small in-memory frames; no database needed."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src import clean
from src.clean import Rejects, allocate_cents


# ------------------------------------------------------------- allocate_cents
def test_allocation_sums_exactly_to_total():
    rng = np.random.default_rng(7)
    groups = np.repeat(np.arange(500), rng.integers(1, 9, 500))
    totals_by_group = rng.integers(0, 2_000_000, 500)
    totals = totals_by_group[groups]
    weights = rng.random(len(groups)) * 1000
    result = allocate_cents(totals, weights, groups)
    sums = pd.Series(result).groupby(groups).sum().to_numpy()
    assert (sums == totals_by_group).all()
    assert result.dtype == np.int64 and (result >= 0).all()


def test_allocation_is_proportional():
    # 1000 cents split 1:3 -> 250 / 750
    result = allocate_cents(np.array([1000, 1000]), np.array([1.0, 3.0]), np.array(["A", "A"]))
    assert result.tolist() == [250, 750]


def test_allocation_largest_remainder_breaks_ties_by_row_order():
    # 100 cents over three equal weights -> 34, 33, 33
    result = allocate_cents(np.array([100] * 3), np.ones(3), np.array(["A"] * 3))
    assert result.tolist() == [34, 33, 33]


def test_allocation_zero_weights_split_equally():
    result = allocate_cents(np.array([10, 10]), np.array([0.0, 0.0]), np.array(["A", "A"]))
    assert result.tolist() == [5, 5]


def test_allocation_rejects_negative_inputs():
    with pytest.raises(ValueError):
        allocate_cents(np.array([-1]), np.array([1.0]), np.array(["A"]))
    with pytest.raises(ValueError):
        allocate_cents(np.array([1]), np.array([-1.0]), np.array(["A"]))


def test_reconciled_order_is_left_unchanged():
    lines = np.array([12345, 6789])               # header == sum of lines
    result = allocate_cents(np.full(2, lines.sum()), lines.astype(float), np.array(["A", "A"]))
    assert result.tolist() == lines.tolist()


# ------------------------------------------------------------- small helpers
def test_standardise_text_trims_and_blanks_to_null():
    df = pd.DataFrame({"a": ["  x  y ", "", "  ", None, "z"]})
    out = clean.standardise_text(df)
    assert out.a.tolist()[0] == "x y"
    assert out.a.isna().tolist() == [False, True, True, True, False]


def test_rejects_keep_rows_when_rule_is_not_applicable():
    """Regression: on pandas 3, comparing a missing value gives <NA>; that must
    NOT reject the row (it wrongly rejected 24,557 orders in an early run)."""
    df = pd.DataFrame({"k": ["a", "b"], "days": pd.array([3.0, None], dtype="Float64")})
    rejects = Rejects()
    kept = rejects.add(df, df.days < 0, "t", "k", "R", "negative")
    assert len(kept) == 2 and rejects.as_frame().empty


def test_derive_delivery_status():
    days = pd.Series([1.0, 3.0, 5.0, np.nan])
    est = pd.Series([3.0, 3.0, 3.0, 3.0])
    out = clean.derive_delivery_status(days, est)
    assert out.tolist()[:3] == ["Early", "On Time", "Delayed"] and pd.isna(out.iloc[3])


# ------------------------------------------------------------- end-to-end on a tiny raw extract
def _raw_frames() -> dict[str, pd.DataFrame]:
    customers = pd.DataFrame([
        dict(customer_id="C1", customer_name="ann lee", customer_age="30", gender="Female", customer_segment="Consumer",
             customer_city="X", customer_state="Texas", customer_country="USA", region="South",
             customer_postal_code="00516", customer_acquisition_cost="10.5"),
    ])
    products = pd.DataFrame([
        dict(product_id="P1", product_name="A", product_category="Cat", product_subcategory="Sub", brand="B",
             supplier="S", unit_price="10", product_cost="4", product_rating="4.1"),
        dict(product_id="P2", product_name="B", product_category="Cat", product_subcategory="Sub", brand="B",
             supplier="S", unit_price="-5", product_cost="1", product_rating="4.0"),   # invalid price
    ])

    def order(oid, net, gross, status="Completed"):
        return dict(order_id=oid, order_date="2024-05-01", order_time="10:00:00", order_status=status,
                    sales_channel="Website", customer_id="C1", payment_method="PayPal", payment_status="Paid",
                    currency="USD", shipping_method="Standard", warehouse="WH-001", delivery_days="3",
                    estimated_delivery_days="3", delivery_status="On Time", return_reason=None,
                    customer_rating="4.0", review_sentiment="Positive", customer_review="ok",
                    marketing_channel="Direct", campaign_name=None, coupon_code=None,
                    loyalty_points_earned="1", loyalty_points_redeemed="0", quantity="3",
                    gross_sales=str(gross), discount_amount="0", tax_amount="0", shipping_cost="0",
                    net_sales=str(net), product_cost="12", profit=str(round(net - 12, 2)))

    orders = pd.DataFrame([order("O1", 30, 30), order("O2", 20, 20), order("O3", 10, 10)])

    def line(oid, pid, qty, price, row):
        g = qty * price
        return dict(_row_num=row, order_id=oid, product_id=pid, quantity=str(qty), unit_price=str(price),
                    discount_percentage="0", discount_amount="0", gross_sales=str(g), tax_amount="0",
                    shipping_cost="0", net_sales=str(g), product_cost=str(4 * qty), profit=str(g - 4 * qty))

    items = pd.DataFrame([
        line("O1", "P1", 1, 10, 1), line("O1", "P1", 2, 10, 2),   # reconciled: 10 + 20 = 30
        line("O2", "P1", 2, 10, 3), line("O2", "P1", 2, 10, 4),   # unreconciled: 40 vs header 20
        line("O3", "P1", 1, 10, 5), line("O3", "P2", 1, 10, 6),   # P2 is invalid -> whole order rejected
    ])
    items["_row_num"] = items["_row_num"].astype("int64")
    return {"customers": customers, "products": products, "orders": orders, "order_items": items}


def test_build_staging_end_to_end():
    staging, rejects = clean.build_staging(_raw_frames())
    orders, items = staging["orders"].set_index("order_id"), staging["order_items"]

    # P2 rejected for its price; its line and then the whole order O3 cascade out
    assert set(rejects.rule_id) == {"RANGE_PRICE", "FK_PRODUCT", "CASCADE_INCOMPLETE_ORDER"}
    assert list(orders.index) == ["O1", "O2"]
    assert "O3" not in set(items.order_id)

    # O1 reconciles and is unchanged; O2 is allocated 50/50 down to the header
    assert bool(orders.loc["O1", "is_header_reconciled"]) and not bool(orders.loc["O2", "is_header_reconciled"])
    o2 = items[items.order_id == "O2"]
    assert o2.net_sales.tolist() == [10.0, 10.0] and o2.is_allocated.all()
    assert items[items.order_id == "O1"].net_sales.tolist() == [10.0, 20.0]

    # reconciled order O1: every money column of every line is exactly the source value
    o1 = items[items.order_id == "O1"]
    for col in ["gross_sales", "discount_amount", "tax_amount", "shipping_cost", "net_sales", "product_cost", "profit"]:
        assert o1[col].tolist() == o1[f"source_{col}"].tolist(), col

    # every order's lines sum exactly to its header
    money = ["gross_sales", "discount_amount", "tax_amount", "shipping_cost", "net_sales", "product_cost", "profit"]
    sums = items.groupby("order_id")[money].sum().round(2)
    pd.testing.assert_frame_equal(sums, orders[money], check_names=False)

    # standardisation
    assert staging["customers"].customer_name.iloc[0] == "Ann Lee"
    assert staging["customers"].postal_code.iloc[0] == "00516"       # leading zero kept
    assert items.line_number.tolist() == [1, 2, 1, 2]


def test_order_with_broken_formula_is_rejected():
    raw = _raw_frames()
    raw["orders"].loc[0, "net_sales"] = "31"                           # breaks net = gross - disc + tax + ship
    staging, rejects = clean.build_staging(raw)
    assert "RULE_NET_FORMULA" in set(rejects.rule_id)
    assert "O1" not in set(staging["orders"].order_id)
    assert "O1" not in set(staging["order_items"].order_id)          # lines cascade (FK_ORDER)


def test_allocated_lines_stay_internally_consistent():
    """Regression: allocating each component by its own share produced lines with
    discount > gross. One factor per line must keep every line consistent and the
    source formulas exact, even when the header's mix differs from the lines'."""
    raw = _raw_frames()
    # header for O2 now has a heavy discount and tax that its lines don't have
    raw["orders"].loc[1, ["gross_sales", "discount_amount", "tax_amount", "net_sales", "profit"]] = \
        ["20", "12", "3", "11", "-1"]
    staging, _ = clean.build_staging(raw)
    o2 = staging["order_items"][staging["order_items"].order_id == "O2"]
    assert (o2.discount_amount <= o2.gross_sales).all() and (o2.net_sales >= 0).all()
    net = (o2.gross_sales - o2.discount_amount + o2.tax_amount + o2.shipping_cost).round(2)
    assert net.tolist() == o2.net_sales.tolist()
    assert round(o2.net_sales.sum(), 2) == 11.0 and round(o2.profit.sum(), 2) == -1.0
