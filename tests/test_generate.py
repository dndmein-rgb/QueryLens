import datetime as dt
from collections import Counter

from querylens.seed.generate import DIP_MONTH, LAPSE_CUTOFF, generate


def month_of(ts):
    return (ts.year, ts.month)


def test_same_seed_produces_identical_data():
    assert generate(7) == generate(7)


def test_different_seeds_produce_different_data():
    assert generate(7).orders != generate(8).orders


def test_every_foreign_key_resolves(dataset):
    region_ids = {r[0] for r in dataset.regions}
    category_ids = {c[0] for c in dataset.categories}
    customer_ids = {c[0] for c in dataset.customers}
    product_ids = {p[0] for p in dataset.products}
    order_ids = {o[0] for o in dataset.orders}
    item_ids = {i[0] for i in dataset.order_items}

    assert all(p[2] in category_ids for p in dataset.products)
    assert all(c[3] in region_ids for c in dataset.customers)
    assert all(o[1] in customer_ids and o[2] in region_ids for o in dataset.orders)
    assert all(i[1] in order_ids and i[2] in product_ids for i in dataset.order_items)
    assert all(p[1] in order_ids for p in dataset.payments)
    assert all(r[1] in item_ids for r in dataset.returns)


def test_revenue_dip_is_visible(dataset):
    counts = Counter(month_of(o[3]) for o in dataset.orders)
    dip = counts[DIP_MONTH]
    neighbours = (counts[(2026, 2)] + counts[(2026, 4)]) / 2
    assert dip < 0.7 * neighbours


def test_west_share_grows_over_time(dataset):
    def west_share(months):
        window = [o for o in dataset.orders if month_of(o[3]) in months]
        return sum(1 for o in window if o[2] == 4) / len(window)

    early = {(2025, 1), (2025, 2), (2025, 3)}
    late = {(2026, 4), (2026, 5), (2026, 6)}
    assert west_share(late) > west_share(early) + 0.05


def test_cancelled_orders_are_never_paid(dataset):
    cancelled = {o[0] for o in dataset.orders if o[4] == "cancelled"}
    paid = {p[1] for p in dataset.payments}
    assert cancelled
    assert not (cancelled & paid)


def test_some_customers_stop_buying_after_cutoff(dataset):
    last_order: dict[int, dt.datetime] = {}
    for o in dataset.orders:
        customer_id, placed_at = o[1], o[3]
        previous = last_order.get(customer_id)
        if previous is None or placed_at > previous:
            last_order[customer_id] = placed_at

    stopped = [cid for cid, ts in last_order.items() if ts.date() < LAPSE_CUTOFF]
    assert len(stopped) > 50
