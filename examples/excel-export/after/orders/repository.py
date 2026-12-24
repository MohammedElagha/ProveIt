"""Synthetic order data for the demonstration."""

CUSTOMERS = ["شركة النور", "Blue Harbor Ltd", "مؤسسة الأمل", "Café Lumière"]


def all_orders():
    """120 orders. 75 of them are paid."""
    return [{"id": n, "customer": CUSTOMERS[n % 4], "status": "paid" if n % 8 < 5 else "pending",
             "total": round(10 + n * 1.5, 2)} for n in range(1, 121)]
