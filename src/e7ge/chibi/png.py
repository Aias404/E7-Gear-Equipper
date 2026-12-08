"""A small PNG reader for chibi packs (standard library only: zlib).

Reads what image editors and the rig write: 8-bit RGBA, RGB, grey, grey with alpha, and palette pictures
(1, 2, 4 or 8 bits, with a tRNS chunk for transparency), not interlaced. Everything comes back as
straight (not premultiplied) RGBA bytes, top row first.

The size is checked against the caller's limit before anything is unpacked, so a tiny file that claims
a huge picture is refused instead of filling the memory.
"""

from __future__ import annotations

import struct
import zlib

SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_PIXELS = 4096 * 512  # the default limit: a 16-frame strip of 256 px frames


class PngError(ValueError):
    """The file isn't a PNG this reader can use; the message says why, for the user."""


def size(data: bytes) -> tuple[int, int]:
    """Width and height from the header, without unpacking the picture."""
    if data[:8] != SIGNATURE:
        raise PngError("not a PNG file")
    if len(data) < 33 or data[12:16] != b"IHDR":
        raise PngError("the PNG has no header")
    return struct.unpack(">II", data[16:24])


def read(data: bytes, max_pixels: int = MAX_PIXELS) -> tuple[int, int, bytearray]:
    """(width, height, RGBA bytes) of a PNG file's contents."""
    width, height = size(data)
    depth, colour, compression, filtering, interlace = data[24:29]
    if width <= 0 or height <= 0:
        raise PngError("the PNG is empty")
    if width * height > max_pixels:
        raise PngError(f"the PNG is too big ({width} × {height})")
    if compression or filtering:
        raise PngError("the PNG uses an unknown compression")
    if interlace:
        raise PngError("the PNG is interlaced: save it again without interlacing")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    if channels is None:
        raise PngError("the PNG has an unknown colour type")
    if depth != 8 and not (colour == 3 and depth in (1, 2, 4)):
        raise PngError(f"the PNG has {depth}-bit colour: save it as 8-bit")

    palette, trns, idat = b"", b"", []
    pos = 8
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if len(body) < length:
            raise PngError("the PNG is cut short")
        if kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
        pos += 12 + length
    if not idat:
        raise PngError("the PNG has no picture data")
    if colour == 3 and not palette:
        raise PngError("the PNG has no palette")

    bits_per_pixel = channels * depth
    stride = (width * bits_per_pixel + 7) // 8
    expected = (stride + 1) * height
    try:
        z = zlib.decompressobj()
        raw = z.decompress(b"".join(idat), expected + 1)
    except zlib.error as e:
        raise PngError(f"the PNG's picture data is damaged ({e})") from None
    if len(raw) < expected:
        raise PngError("the PNG's picture data is cut short")
    rows = _unfilter(raw, stride, height, max(1, bits_per_pixel // 8))
    return width, height, _to_rgba(rows, width, height, colour, depth, palette, trns)


def _unfilter(raw: bytes, stride: int, height: int, bpp: int) -> bytearray:
    """Undo PNG's per-row filters (None, Sub, Up, Average, Paeth)."""
    out = bytearray(stride * height)
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        kind = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += stride + 1
        if kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif kind == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif kind == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                b = prev[i]
                if i >= bpp:
                    a, c = line[i - bpp], prev[i - bpp]
                else:
                    a = c = 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif kind != 0:
            raise PngError(f"the PNG has an unknown row filter ({kind})")
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return out


def _to_rgba(rows: bytearray, width: int, height: int, colour: int, depth: int, palette: bytes,
             trns: bytes) -> bytearray:
    n = width * height
    if colour == 6:
        return rows
    out = bytearray(n * 4)
    if colour == 2:
        out[0::4], out[1::4], out[2::4] = rows[0::3], rows[1::3], rows[2::3]
        out[3::4] = b"\xff" * n
        if len(trns) >= 6:  # one RGB colour is see-through
            key = bytes((trns[1], trns[3], trns[5], 255))
            for i in range(0, n * 4, 4):
                if out[i:i + 4] == key:
                    out[i + 3] = 0
        return out
    if colour == 0:
        out[0::4] = out[1::4] = out[2::4] = rows
        out[3::4] = b"\xff" * n
        if len(trns) >= 2:
            grey = trns[1]
            for i in range(0, n * 4, 4):
                if out[i] == grey:
                    out[i + 3] = 0
        return out
    if colour == 4:
        out[0::4] = out[1::4] = out[2::4] = rows[0::2]
        out[3::4] = rows[1::2]
        return out
    # palette: one RGBA entry per index, then look every pixel up
    entries = len(palette) // 3
    table = [bytes((palette[3 * i], palette[3 * i + 1], palette[3 * i + 2], trns[i] if i < len(trns) else 255))
             for i in range(entries)]
    stride = (width * depth + 7) // 8
    per_byte, mask = 8 // depth, (1 << depth) - 1
    o = 0
    for y in range(height):
        row = rows[y * stride:(y + 1) * stride]
        for x in range(width):
            if depth == 8:
                index = row[x]
            else:
                shift = 8 - depth * (x % per_byte + 1)
                index = (row[x // per_byte] >> shift) & mask
            if index >= entries:
                raise PngError("the PNG uses a colour its palette doesn't have")
            out[o:o + 4] = table[index]
            o += 4
    return out
