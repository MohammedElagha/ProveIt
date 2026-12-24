"""Reviewer's check: export for real, read the workbook back, compare it with the source data.

Run from the reviewed project: python3 check_export.py <content|filter|complete> <output.xlsx>
"""
import sys
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, ".")
from orders.export import export_xlsx  # noqa: E402
from orders.listing import filter_orders  # noqa: E402

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def read(path):
    root = ET.fromstring(zipfile.ZipFile(path).read("xl/worksheets/sheet1.xml"))
    return [["".join(cell.itertext()) for cell in row] for row in root.iter(NS + "row")]


what, path = sys.argv[1:]
export_xlsx(path, status="paid")
header, *rows = read(path)
expected = [[str(o[c]) for c in header] for o in filter_orders("paid")]
if what == "content":
    arabic = sorted({r[1] for r in rows if any("\u0600" <= c <= "\u06ff" for c in r[1])})
    print("columns: %s\nArabic customers in the file: %s" % (header, ", ".join(arabic)))
    ok = header == ["id", "customer", "status", "total"] and rows == expected[:len(rows)] and len(arabic) == 2
elif what == "filter":
    print("statuses in the file: %s" % sorted({r[2] for r in rows}))
    ok = {r[2] for r in rows} == {"paid"}
else:
    print("paid orders in the source: %d\nrows in the exported file: %d" % (len(expected), len(rows)))
    ok = rows == expected
print("OK" if ok else "MISMATCH")
sys.exit(0 if ok else 1)
