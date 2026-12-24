import csv

from .export import COLUMNS
from .listing import list_orders


def export_csv(path, status=None, page=1):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(list_orders(status=status, page=page)["rows"])
