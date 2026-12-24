from .repository import all_orders

DEFAULT_PAGE_SIZE = 20


def filter_orders(status=None):
    return [o for o in all_orders() if status is None or o["status"] == status]


def list_orders(status=None, page=1, page_size=DEFAULT_PAGE_SIZE):
    rows = filter_orders(status)
    start = (page - 1) * page_size
    return {"rows": rows[start:start + page_size], "total": len(rows), "page_size": page_size}
