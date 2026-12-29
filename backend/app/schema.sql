-- Tables for ONE case. seed.py runs this once per case, each in its own schema.
-- The comments are stored in PostgreSQL; the Phase 2 agent will search them.

CREATE TABLE warehouses (
    warehouse_id integer PRIMARY KEY,
    name         text NOT NULL,
    region       text NOT NULL
);
COMMENT ON TABLE warehouses IS 'Fulfilment centres. Each state is served by exactly one warehouse.';

CREATE TABLE states (
    state        text PRIMARY KEY,
    warehouse_id integer NOT NULL REFERENCES warehouses
);
COMMENT ON TABLE states IS 'Which warehouse ships to which state.';

CREATE TABLE customers (
    customer_id integer PRIMARY KEY,
    name        text NOT NULL,
    segment     text NOT NULL CHECK (segment IN ('consumer', 'business')),
    state       text NOT NULL REFERENCES states,
    signup_date date NOT NULL
);
COMMENT ON COLUMN customers.segment IS 'consumer = individual shopper, business = company buying in bulk';

CREATE TABLE products (
    product_id    integer PRIMARY KEY,
    name          text NOT NULL,
    category      text NOT NULL,
    brand         text NOT NULL,
    current_price numeric(10,2) NOT NULL
);
COMMENT ON COLUMN products.current_price IS 'Latest list price in INR. For past prices use price_history.';

CREATE TABLE price_history (
    product_id integer NOT NULL REFERENCES products,
    valid_from date NOT NULL,
    price      numeric(10,2) NOT NULL,
    PRIMARY KEY (product_id, valid_from)
);
COMMENT ON TABLE price_history IS 'List price in INR, valid from this date until the next row for the product.';

CREATE TABLE orders (
    order_id       integer PRIMARY KEY,
    customer_id    integer NOT NULL REFERENCES customers,
    order_ts       timestamp NOT NULL,
    status         text NOT NULL CHECK (status IN ('completed', 'cancelled', 'payment_failed')),
    platform       text NOT NULL CHECK (platform IN ('web', 'android', 'ios')),
    traffic_source text NOT NULL,
    payment_method text NOT NULL,
    warehouse_id   integer NOT NULL REFERENCES warehouses,
    promised_date  date NOT NULL,
    delivered_date date
);
COMMENT ON COLUMN orders.status IS 'Only completed orders count as revenue. payment_failed = the customer tried to pay and it did not go through.';
COMMENT ON COLUMN orders.traffic_source IS 'Where the visit came from: organic, direct, email, paid_search, social or display';
COMMENT ON COLUMN orders.delivered_date IS 'NULL if cancelled, if payment failed, or if still in transit when the data ends';

CREATE TABLE order_items (
    order_id     integer NOT NULL REFERENCES orders,
    product_id   integer NOT NULL REFERENCES products,
    quantity     integer NOT NULL CHECK (quantity > 0),
    unit_price   numeric(10,2) NOT NULL,
    discount_pct integer NOT NULL,
    line_total   numeric(12,2) NOT NULL,
    PRIMARY KEY (order_id, product_id)
);
COMMENT ON COLUMN order_items.line_total IS 'INR after discount. Sum this for gross revenue.';

CREATE TABLE refunds (
    refund_id   integer PRIMARY KEY,
    order_id    integer NOT NULL,
    product_id  integer NOT NULL,
    refund_date date NOT NULL,
    amount      numeric(12,2) NOT NULL,
    reason      text NOT NULL,
    FOREIGN KEY (order_id, product_id) REFERENCES order_items
);
COMMENT ON TABLE refunds IS 'Money returned to customers. Subtract from revenue on refund_date.';

CREATE TABLE inventory_daily (
    day           date NOT NULL,
    warehouse_id  integer NOT NULL REFERENCES warehouses,
    product_id    integer NOT NULL REFERENCES products,
    units_on_hand integer NOT NULL CHECK (units_on_hand >= 0),
    PRIMARY KEY (day, warehouse_id, product_id)
);
COMMENT ON COLUMN inventory_daily.units_on_hand IS 'Units available at the end of the day. 0 means it could not be sold.';

CREATE TABLE web_funnel_daily (
    day              date NOT NULL,
    platform         text NOT NULL,
    traffic_source   text NOT NULL,
    sessions         integer NOT NULL,
    add_to_cart      integer NOT NULL,
    checkout_started integer NOT NULL,
    orders_placed    integer NOT NULL,
    PRIMARY KEY (day, platform, traffic_source)
);
COMMENT ON TABLE web_funnel_daily IS 'Visits and how far they got. orders_placed includes orders whose payment later failed.';

CREATE TABLE marketing_daily (
    day       date NOT NULL,
    channel   text NOT NULL,
    spend_inr numeric(12,2) NOT NULL,
    clicks    integer NOT NULL,
    PRIMARY KEY (day, channel)
);
COMMENT ON TABLE marketing_daily IS 'Paid marketing. channel matches orders.traffic_source.';

CREATE TABLE competitor_prices (
    week_start date NOT NULL,
    product_id integer NOT NULL REFERENCES products,
    competitor text NOT NULL,
    price      numeric(10,2) NOT NULL,
    PRIMARY KEY (week_start, product_id, competitor)
);
COMMENT ON TABLE competitor_prices IS 'Weekly check of rival prices for the same product.';

CREATE TABLE app_releases (
    release_date date NOT NULL,
    platform     text NOT NULL,
    version      text NOT NULL,
    notes        text NOT NULL,
    PRIMARY KEY (platform, version)
);

CREATE TABLE calendar_events (
    start_date date NOT NULL,
    end_date   date NOT NULL,
    name       text NOT NULL,
    event_type text NOT NULL,
    PRIMARY KEY (start_date, name)
);
COMMENT ON TABLE calendar_events IS 'Holidays and company sale events. Both dates are included.';

CREATE INDEX ON orders (order_ts);
CREATE INDEX ON orders (customer_id);
CREATE INDEX ON order_items (product_id);
CREATE INDEX ON refunds (refund_date);
