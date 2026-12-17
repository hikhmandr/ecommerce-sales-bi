// =====================================================================
// power_query.m: Power Query (M) for every table of the Power BI model
//
// How to use (Power BI Desktop > Transform data):
//   1. Home > Manage Parameters > New: create the two text parameters below
//      (PgServer, PgDatabase) or paste them as blank queries.
//   2. For each "query" block: Home > New Source > Blank Query, rename it to the
//      query name shown, open Advanced Editor, paste the block.
//   3. Close & Apply. On first refresh Power BI asks for credentials: choose
//      Database, user powerbi_reader (read-only, see dashboard/README.md).
//
// Design:
//   * Import mode (the model is ~550k rows; import is fast and needs no gateway).
//   * Tables come from the dw star schema and the mart reporting views only.
//   * Money columns are typed as Fixed Decimal (Currency.Type) so sums are exact
//     to the cent and reconcile with SQL.
//   * Warehouse bookkeeping columns (dw_*) are removed.
// =====================================================================

// ---------------------------------------------------------------- query: PgServer (parameter)
"localhost:5432" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]

// ---------------------------------------------------------------- query: PgDatabase (parameter)
"ecommerce_dw" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]

// ---------------------------------------------------------------- query: LoadTable (function; disable load)
(schema as text, item as text) as table =>
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = schema, Item = item]}[Data],
    Kept = Table.RemoveColumns(Data, List.Select(Table.ColumnNames(Data), each Text.StartsWith(_, "dw_"))),
    MoneyColumns = {
        "gross_sales", "discount_amount", "merchandise_sales", "tax_amount", "shipping_cost",
        "net_sales", "product_cost", "profit", "unit_price", "list_price", "unit_cost",
        "unit_margin", "acquisition_cost", "monetary", "lifetime_profit", "avg_order_value"
    },
    Present = List.Intersect({Table.ColumnNames(Kept), MoneyColumns}),
    Typed = Table.TransformColumnTypes(Kept, List.Transform(Present, each {_, Currency.Type}))
in
    Typed

// ---------------------------------------------------------------- dimensions
// query: dim_date
let
    T = LoadTable("dw", "dim_date"),
    Typed = Table.TransformColumnTypes(T, {{"full_date", type date}, {"month_start_date", type date}})
in
    Typed

// query: dim_customer
LoadTable("dw", "dim_customer")

// query: dim_geography
LoadTable("dw", "dim_geography")

// query: dim_product
LoadTable("dw", "dim_product")

// query: dim_sales_channel
LoadTable("dw", "dim_sales_channel")

// query: dim_marketing
LoadTable("dw", "dim_marketing")

// query: dim_payment_method
LoadTable("dw", "dim_payment_method")

// query: dim_order_status
LoadTable("dw", "dim_order_status")

// query: dim_fulfillment
LoadTable("dw", "dim_fulfillment")

// ---------------------------------------------------------------- facts
// query: fact_orders
LoadTable("dw", "fact_orders")

// query: fact_sales  (adds the discount band used on the Product page; same bands as SQL query Q16)
let
    T = LoadTable("dw", "fact_sales"),
    Banded = Table.AddColumn(T, "discount_band", each
        if [discount_rate] = 0 then "0%"
        else if [discount_rate] < 0.10 then "0-10%"
        else if [discount_rate] < 0.20 then "10-20%"
        else if [discount_rate] < 0.30 then "20-30%"
        else if [discount_rate] < 0.40 then "30-40%"
        else "40%+", type text),
    Sort = Table.AddColumn(Banded, "discount_band_sort", each
        if [discount_rate] = 0 then 0
        else if [discount_rate] < 0.10 then 1
        else if [discount_rate] < 0.20 then 2
        else if [discount_rate] < 0.30 then 3
        else if [discount_rate] < 0.40 then 4
        else 5, Int64.Type)
in
    Sort

// ---------------------------------------------------------------- reporting views (mart)
// query: customer_rfm   (1:1 with dim_customer)
LoadTable("mart", "v_customer_rfm")

// query: product_abc    (1:1 with dim_product)
LoadTable("mart", "v_product_abc")

// query: cohort_retention   (disconnected table for the cohort heatmap)
let
    T = LoadTable("mart", "v_cohort_retention"),
    Typed = Table.TransformColumnTypes(T, {{"cohort_month", type date}, {"activity_month", type date}})
in
    Typed
