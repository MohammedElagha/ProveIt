"""Excel export written with the standard library."""
import zipfile
from xml.sax.saxutils import escape

from .listing import list_orders

COLUMNS = ["id", "customer", "status", "total"]
_NS = "http://schemas.openxmlformats.org"
_FILES = {
    "[Content_Types].xml": '<Types xmlns="%s/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>' % _NS,
    "_rels/.rels": '<Relationships xmlns="%s/package/2006/relationships"><Relationship Id="rId1" Type="%s/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>' % (_NS, _NS),
    "xl/workbook.xml": '<workbook xmlns="%s/spreadsheetml/2006/main" xmlns:r="%s/officeDocument/2006/relationships"><sheets><sheet name="Orders" sheetId="1" r:id="rId1"/></sheets></workbook>' % (_NS, _NS),
    "xl/_rels/workbook.xml.rels": '<Relationships xmlns="%s/package/2006/relationships"><Relationship Id="rId1" Type="%s/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>' % (_NS, _NS),
}


def _cell(value):
    if isinstance(value, (int, float)):
        return "<c><v>%s</v></c>" % value
    return '<c t="inlineStr"><is><t>%s</t></is></c>' % escape(str(value))


def export_xlsx(path, status=None, page=1):
    orders = list_orders(status=status, page=page)["rows"]
    rows = [COLUMNS] + [[order[c] for c in COLUMNS] for order in orders]
    body = "".join("<row>%s</row>" % "".join(_cell(v) for v in row) for row in rows)
    sheet = '<worksheet xmlns="%s/spreadsheetml/2006/main"><sheetData>%s</sheetData></worksheet>' % (_NS, body)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in dict(_FILES, **{"xl/worksheets/sheet1.xml": sheet}).items():
            archive.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + content)
