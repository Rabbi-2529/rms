"""A small Excel (.xlsx) writer for report tables: no extra package needed.

An .xlsx file is a zip of XML parts. Cells are written as numbers (money, counts, percents),
dates (real Excel dates) or inline text, with bold headers and totals and number formats.
"""
import datetime
import io
import re
import zipfile
from decimal import Decimal
from xml.sax.saxutils import escape

# style ids in styles.xml below
TEXT, BOLD, MONEY, MONEY_BOLD, PERCENT, PERCENT_BOLD, DATE, TITLE, NUMBER, NUMBER_BOLD, MUTED = range(11)

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="3"><numFmt numFmtId="164" formatCode="#,##0.00"/><numFmt numFmtId="165" formatCode="0.0&quot;%&quot;"/>
<numFmt numFmtId="166" formatCode="dd mmm yyyy"/></numFmts>
<fonts count="4"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font>
<font><b/><sz val="14"/><name val="Calibri"/></font><font><i/><sz val="10"/><color rgb="FF64748B"/><name val="Calibri"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFEEF2FF"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="11">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="164" fontId="1" fillId="2" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1"/>
<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="165" fontId="1" fillId="2" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1"/>
<xf numFmtId="166" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>
<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""

EPOCH = datetime.date(1899, 12, 30)
BAD_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


def _col_letter(i):
    s = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        s = chr(65 + rem) + s
    return s


def _clean(text):
    # XML 1.0 cannot carry most control characters
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(text))


def _cell(ref, value, style):
    if value is None or value == "":
        return f'<c r="{ref}" s="{style}"/>' if style else ""
    if isinstance(value, bool):
        value = "Yes" if value else "No"
    if isinstance(value, datetime.datetime):
        value = value.date()
    if isinstance(value, datetime.date):
        return f'<c r="{ref}" s="{DATE}"><v>{(value - EPOCH).days}</v></c>'
    if isinstance(value, (int, float, Decimal)):
        return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
    return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(_clean(value))}</t></is></c>'


class Sheet:
    def __init__(self, name):
        self.name = name
        self.rows = []      # list of list of (value, style)
        self.widths = {}

    def add(self, cells):
        self.rows.append(cells)
        for i, (v, _) in enumerate(cells):
            text = v.strftime("%d %b %Y") if isinstance(v, datetime.date) else ("" if v is None else str(v))
            self.widths[i] = min(max(self.widths.get(i, 8), len(text) + 2), 60)

    def xml(self):
        out = []
        for r, cells in enumerate(self.rows, start=1):
            body = "".join(_cell(f"{_col_letter(c)}{r}", v, s) for c, (v, s) in enumerate(cells))
            out.append(f'<row r="{r}">{body}</row>')
        cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in sorted(self.widths.items()))
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                + (f"<cols>{cols}</cols>" if cols else "") + f'<sheetData>{"".join(out)}</sheetData></worksheet>')


class Workbook:
    def __init__(self):
        self.sheets = []

    def sheet(self, name):
        name = BAD_SHEET_CHARS.sub(" ", name).strip()[:31] or "Sheet"
        base, n = name, 2
        while any(s.name.lower() == name.lower() for s in self.sheets):
            suffix = f" ({n})"
            name = base[:31 - len(suffix)] + suffix
            n += 1
        s = Sheet(name)
        self.sheets.append(s)
        return s

    def save(self):
        buf = io.BytesIO()
        n = len(self.sheets)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml",
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                       '<Default Extension="xml" ContentType="application/xml"/>'
                       '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                       '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                       + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                                 for i in range(1, n + 1)) + "</Types>")
            z.writestr("_rels/.rels",
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                       "</Relationships>")
            z.writestr("xl/workbook.xml",
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                       + "".join(f'<sheet name="{escape(s.name, {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>'
                                 for i, s in enumerate(self.sheets, start=1)) + "</sheets></workbook>")
            z.writestr("xl/_rels/workbook.xml.rels",
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                                 for i in range(1, n + 1))
                       + f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                       "</Relationships>")
            z.writestr("xl/styles.xml", STYLES)
            for i, s in enumerate(self.sheets, start=1):
                z.writestr(f"xl/worksheets/sheet{i}.xml", s.xml())
        return buf.getvalue()


def _style(kind, bold=False):
    if kind == "money":
        return MONEY_BOLD if bold else MONEY
    if kind == "percent":
        return PERCENT_BOLD if bold else PERCENT
    if kind in ("int", "number"):
        return NUMBER_BOLD if bold else NUMBER
    return BOLD if bold else TEXT


def _num(value, kind):
    if value is None:
        return None
    if kind in ("money", "percent", "int", "number") and not isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value))
        except Exception:  # noqa: BLE001 - leave text as it is
            return value
    return value


def report_workbook(report):
    """One "Summary" sheet with the headline figures, then a sheet per table."""
    from .i18n import translator

    tr = translator(report.get("lang", "en"))
    wb = Workbook()
    s = wb.sheet(tr("Summary"))
    s.add([(report["title"], TITLE)])
    s.add([(f"{report['restaurant']} · {report['branch_name']} · {report['period']}", MUTED)])
    s.add([])
    for item in report.get("summary", []):
        kind = item.get("kind", "text")
        row = [(item["label"], TEXT), (_num(item["value"], kind), _style(kind))]
        if item.get("change") is not None:
            row.append((tr.fmt("{0}% vs previous period", f"{item['change']:+.1f}"), MUTED))
        elif item.get("hint"):
            row.append((item["hint"], MUTED))
        s.add(row)
    for note in report.get("notes", []):
        s.add([])
        s.add([(note, MUTED)])
    for t in report.get("tables", []):
        sh = wb.sheet(t["title"])
        sh.add([(t["title"], TITLE)])
        sh.add([(f"{report['branch_name']} · {report['period']}", MUTED)])
        sh.add([(c["label"], BOLD) for c in t["columns"]])
        for row in t["rows"]:
            sh.add([(_num(row.get(c["key"]), c["kind"]), DATE if c["kind"] == "date" else _style(c["kind"])) for c in t["columns"]])
        if t.get("totals"):
            sh.add([(_num(t["totals"].get(c["key"]), c["kind"]), _style(c["kind"], bold=True)) for c in t["columns"]])
        if t.get("note"):
            sh.add([])
            sh.add([(t["note"], MUTED)])
    return wb.save()
