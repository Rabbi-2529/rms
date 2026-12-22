"""Turn the plain-text tickets (KOT, receipt) into ESC/POS bytes for 58/80 mm thermal printers.

Markup (one per line): a line starting with ``## `` prints big and bold, ``** `` bold, ``-- `` centred;
a line ``---`` is a rule. Characters the printer cannot show (e.g. Bangla) become ``?``: thermal printers'
built-in fonts are Latin only; print Bangla receipts from the browser instead.
"""
ESC, GS = b"\x1b", b"\x1d"
INIT = ESC + b"@"
BOLD_ON, BOLD_OFF = ESC + b"E\x01", ESC + b"E\x00"
BIG_ON, BIG_OFF = GS + b"!\x11", GS + b"!\x00"
CENTER, LEFT = ESC + b"a\x01", ESC + b"a\x00"
CUT = GS + b"V\x41\x03"  # feed 3 lines and cut
CHARMAP = {"৳": "Tk", "–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "×": "x", "…": "...", "•": "*"}


def _text(s):
    for a, b in CHARMAP.items():
        s = s.replace(a, b)
    return s.encode("cp437", errors="replace")


def encode(text, width=42, cut=True, open_drawer=False):
    out = bytearray(INIT)
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if line == "---":
            out += _text("-" * width) + b"\n"
        elif line.startswith("## "):
            out += CENTER + BOLD_ON + BIG_ON + _text(line[3:]) + BIG_OFF + BOLD_OFF + LEFT + b"\n"
        elif line.startswith("** "):
            out += BOLD_ON + _text(line[3:]) + BOLD_OFF + b"\n"
        elif line.startswith("-- "):
            out += CENTER + _text(line[3:]) + LEFT + b"\n"
        else:
            out += _text(line) + b"\n"
    if open_drawer:
        out += ESC + b"p\x00\x19\xfa"  # kick the cash drawer on pin 2
    if cut:
        out += b"\n" + CUT
    return bytes(out)
