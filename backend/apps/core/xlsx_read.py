"""Read the first sheet of an .xlsx file into rows of text (no extra package): used by imports."""
import io
import re
import zipfile
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
MAX_ROWS = 5000


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_rows(data):
    """Rows (lists of str) of the first worksheet. Raises ValueError for a file that is not an .xlsx."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValueError("This is not an Excel (.xlsx) file.") from e
    names = set(z.namelist())
    if sum(i.file_size for i in z.infolist()) > 50 * 1024 * 1024:
        raise ValueError("The file is too big.")
    shared = []
    if "xl/sharedStrings.xml" in names:
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in root.findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
    sheet = "xl/worksheets/sheet1.xml"
    if sheet not in names:
        sheets = sorted(n for n in names if n.startswith("xl/worksheets/sheet"))
        if not sheets:
            raise ValueError("The workbook has no sheet.")
        sheet = sheets[0]
    root = ET.fromstring(z.read(sheet))
    rows = []
    for row in root.iter(f"{{{NS['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", NS):
            ref, kind = c.get("r", ""), c.get("t")
            if kind == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
            else:
                v = c.find("m:v", NS)
                text = v.text if v is not None and v.text is not None else ""
                if kind == "s" and text:
                    text = shared[int(text)]
                elif kind == "b":
                    text = "TRUE" if text == "1" else "FALSE"
                elif text and re.fullmatch(r"-?\d+\.0+", text):
                    text = text.split(".")[0]
            idx = _col_index(ref) if ref else len(cells)
            cells[idx] = text.strip()
        rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
        if len(rows) > MAX_ROWS:
            raise ValueError(f"At most {MAX_ROWS} rows can be imported at once.")
    return rows
