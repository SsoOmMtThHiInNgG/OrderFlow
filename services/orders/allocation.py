"""Распределение корзины по складам: один склад = один заказ."""


def allocate(need: dict, stocks: dict) -> dict:
    """need: {товар: кол-во}; stocks: {товар: {склад: остаток}} -> {склад: {товар: кол-во}}.
    Жадный выбор: сначала склад, закрывающий больше всего позиций целиком."""
    for pid, qty in need.items():
        if sum(stocks.get(pid, {}).values()) < qty:
            raise ValueError(pid)
    left, plan = dict(need), {}
    while left:
        warehouses = sorted({w for p in left for w, q in stocks[p].items() if q > 0 and w not in plan})
        def score(w):
            return (sum(stocks[p].get(w, 0) >= q for p, q in left.items()),
                    sum(min(stocks[p].get(w, 0), q) for p, q in left.items()))
        best = max(warehouses, key=score)
        plan[best] = {p: min(q, stocks[p][best]) for p, q in left.items() if stocks[p].get(best, 0) > 0}
        for p, q in plan[best].items():
            left[p] -= q
            if not left[p]:
                del left[p]
    return plan
