"""The QR maker is checked by reading its codes back with an independent reader written here:
format bits (BCH), unmask, zigzag read, de-interleave, Reed-Solomon syndromes all zero, byte-mode text."""
from django.test import SimpleTestCase

from . import qrcode

def _format_word(mask):
    data = 0 << 3 | mask  # level M = 00
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return (data << 10 | rem) ^ 0x5412


# Known values from the standard's format-information table for level M (masks 0..7).
STANDARD_M = [0x5412, 0x5125, 0x5E7C, 0x5B4B, 0x45F9, 0x40CE, 0x4F97, 0x4AA0]


def _is_function(size, ver, x, y):
    if x == 6 or y == 6:
        return True
    if (x < 9 and y < 9) or (x >= size - 8 and y < 9) or (x < 9 and y >= size - 8):
        return True
    if ver >= 7 and ((x >= size - 11 and y < 6) or (y >= size - 11 and x < 6)):
        return True
    pos = qrcode._alignment_positions(ver, size)
    for i, a in enumerate(pos):
        for j, b in enumerate(pos):
            last = len(pos) - 1
            if (i, j) in ((0, 0), (0, last), (last, 0)):
                continue
            if abs(x - a) <= 2 and abs(y - b) <= 2:
                return True
    return False


def _poly_eval(coeffs, x):
    y = 0
    for c in coeffs:
        y = qrcode._gf_mul(y, x) ^ c
    return y


def read(m):
    size = len(m)
    ver = (size - 17) // 4
    # format bits, first copy (around the top-left finder)
    coords = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)] + [(14 - i, 8) for i in range(9, 15)]
    bits = sum(1 << i for i, (x, y) in enumerate(coords) if m[y][x])
    assert bits in STANDARD_M, hex(bits)
    mask = STANDARD_M.index(bits)
    # second copy must agree
    coords2 = [(size - 1 - i, 8) for i in range(8)] + [(8, size - 15 + i) for i in range(8, 15)]
    assert sum(1 << i for i, (x, y) in enumerate(coords2) if m[y][x]) == bits
    assert m[size - 8][8], "dark module"
    fn = qrcode._MASKS[mask]
    stream = []
    x = size - 1
    upward = True
    while x > 0:
        if x == 6:
            x -= 1
        ys = range(size - 1, -1, -1) if upward else range(size)
        for y in ys:
            for xx in (x, x - 1):
                if not _is_function(size, ver, xx, y):
                    stream.append(m[y][xx] ^ fn(xx, y))
        upward = not upward
        x -= 2
    raw = qrcode._raw_data_modules(ver) // 8
    codewords = [int("".join("1" if b else "0" for b in stream[i * 8:i * 8 + 8]), 2) for i in range(raw)]
    nb, ecc = qrcode.NUM_BLOCKS[ver], qrcode.ECC_PER_BLOCK[ver]
    short_data = raw // nb - ecc
    num_short = nb - raw % nb
    lens = [short_data + (0 if i < num_short else 1) for i in range(nb)]
    blocks = [[] for _ in range(nb)]
    k = 0
    for i in range(max(lens)):
        for j in range(nb):
            if i < lens[j]:
                blocks[j].append(codewords[k])
                k += 1
    for i in range(ecc):
        for j in range(nb):
            blocks[j].append(codewords[k])
            k += 1
    alpha = 1
    roots = []
    for _ in range(ecc):
        roots.append(alpha)
        alpha = qrcode._gf_mul(alpha, 2)
    for block in blocks:
        assert all(_poly_eval(block, r) == 0 for r in roots), "Reed-Solomon check failed"
    data = [b for block, n in zip(blocks, lens) for b in block[:n]]
    bitstr = "".join(f"{b:08b}" for b in data)
    assert bitstr[:4] == "0100"
    cl = 8 if ver < 10 else 16
    n = int(bitstr[4:4 + cl], 2)
    body = bitstr[4 + cl:4 + cl + n * 8]
    return bytes(int(body[i:i + 8], 2) for i in range(0, len(body), 8)).decode("utf-8")


class QrCodeTests(SimpleTestCase):
    def test_format_bits_match_the_standard_table(self):
        self.assertEqual([_format_word(mask) for mask in range(8)], STANDARD_M)

    def test_known_capacities(self):
        # data codewords for level M, versions 1..10, from the standard
        self.assertEqual([qrcode._data_codewords(v) for v in range(1, 11)],
                         [16, 28, 44, 64, 86, 108, 124, 154, 182, 216])

    def test_round_trip_all_sizes(self):
        texts = ["A", "https://rms.example.com/app/t/Zx9-kq3/",
                 "https://restaurant.example.com.bd/app/t/" + "x" * 40 + "/",
                 "বাংলা মেনু " * 3, "x" * 120, "y" * 200]
        for text in texts:
            m = qrcode.qr_matrix(text)
            self.assertEqual(read(m), text)
        sizes = {len(qrcode.qr_matrix("z" * n)) for n in (1, 20, 40, 60, 80, 100, 120, 150, 180, 210)}
        self.assertGreaterEqual(len(sizes), 8)  # many versions exercised, 7+ includes version bits

    def test_svg_and_too_long(self):
        svg = qrcode.qr_svg("hello")
        self.assertTrue(svg.startswith("<svg") and "<path" in svg)
        with self.assertRaises(ValueError):
            qrcode.qr_matrix("x" * 300)
