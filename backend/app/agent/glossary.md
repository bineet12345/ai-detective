## Net revenue
tables: orders, order_items, refunds
Sum of order_items.line_total for completed orders by order date, minus sum of refunds.amount by refund_date. Compute the two sums in separate subqueries, because joining refunds to items directly repeats rows.

## Gross revenue, sales, turnover
tables: orders, order_items
Sum of order_items.line_total where orders.status = 'completed'. Use the order date.

## Completed, cancelled and failed orders
tables: orders
orders.status is completed, cancelled or payment_failed. "Orders placed" means every status.

## Payment failure rate
tables: orders
Orders with status payment_failed divided by all orders, for the same payment_method and platform.

## Average order value (AOV)
tables: orders, order_items
Gross revenue divided by the number of completed orders.

## Units sold
tables: orders, order_items, products
Sum of order_items.quantity for completed orders.

## Conversion rate, checkout conversion, funnel, visits
tables: web_funnel_daily
Conversion rate = orders_placed / sessions. Checkout conversion = orders_placed / checkout_started. Divide the sums, never average the daily rates.

## Out of stock, stockout
tables: inventory_daily, products, warehouses
units_on_hand = 0 for a product at a warehouse on a day.

## Refund rate
tables: refunds, orders, order_items
Refund amount divided by gross revenue for the same products and period.

## Delivery time, late delivery, on-time rate
tables: orders, warehouses
Delivery time = delivered_date - order_ts::date, in days. Late means delivered_date > promised_date. Ignore rows where delivered_date is NULL.

## Price change, price increase
tables: price_history, products
Compare consecutive price_history rows for one product. order_items.unit_price is the price paid before discount.

## Ad spend, marketing, cost per click
tables: marketing_daily
spend_inr by channel. Cost per click = spend_inr / clicks.

## Competitor price, rival price
tables: competitor_prices, products
Weekly price of the same product at a rival store. Compare with our list price in price_history.

## Active customers, repeat customers
tables: customers, orders
An active customer placed at least one order in the period. customers.segment is consumer or business.
