"""Prefer embedded PNGs. Decode uncompressed Windows icons with a separate mask."""

import struct
import zlib

from .pe_resources import extract

PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"


def _chunk(tag, value):
    return struct.pack(">I", len(value)) + tag + value + struct.pack(">I", zlib.crc32(tag + value))


def _bitmap(bitmap, width, depth):
    # An RT_ICON DIB stores bottom-up color rows followed by a 1-bit AND mask.
    colors, = struct.unpack_from("<I", bitmap, 32)
    if depth <= 8:
        colors = colors or (1 << depth)
        if colors > 1 << depth:
            return None
    elif colors:
        return None
    offset = 40 + 4 * colors
    palette = bitmap[40:offset]
    stride = (width * depth + 31) // 32 * 4
    mask_stride = (width + 31) // 32 * 4
    pixels = bitmap[offset:offset + width * stride]
    mask = bitmap[offset + width * stride:]
    if len(pixels) < width * stride:
        return None
    alpha = depth == 32 and any(pixels[3::4])
    if not alpha and len(mask) < width * mask_stride:
        return None
    scanlines = bytearray()
    for y in reversed(range(width)):
        scanlines.append(0)  # PNG filter type None.
        for x in range(width):
            pos = y * stride + x * depth // 8
            if colors:
                # Indexed pixels start at the high bit of each byte. RGBQUAD's
                # fourth byte is reserved; opacity comes from the AND mask.
                shift = 8 - depth - (x * depth % 8)
                index = (pixels[pos] >> shift) & ((1 << depth) - 1)
                if index >= colors:
                    return None
                blue, green, red = palette[index * 4:index * 4 + 3]
            else:
                blue, green, red = pixels[pos:pos + 3]
            opacity = pixels[pos + 3] if alpha else (
                0 if mask[y * mask_stride + x // 8] & (128 >> (x % 8)) else 255)
            scanlines.extend((red, green, blue, opacity))
    header = struct.pack(">IIBBBBB", width, width, 8, 6, 0, 0, 0)
    return PNG[:8] + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(scanlines, 2)) + _chunk(b"IEND", b"")


def _icon(resources):
    best = None
    for read, offset, size in resources:
        if not 32 <= size <= 512 * 1024:
            continue
        header = read(offset, 24)
        if header.startswith(PNG):
            width, height = struct.unpack_from(">II", header, 16)
            if width != height:
                continue
            depth = 0
        else:
            length, width, height, planes, depth, compression = struct.unpack_from("<IiiHHI", header)
            if (length != 40 or compression or height != width * 2 or planes != 1
                    or depth not in (1, 4, 8, 24, 32)):
                continue
        if 16 <= width <= 256 and (best is None or (width, depth or 64) > (best[0], best[1] or 64)):
            best = width, depth, read, offset, size
    if best:
        width, depth, read, offset, size = best
        blob = read(offset, size)
        return _bitmap(blob, width, depth) if depth else blob


def embedded_icon(path):
    return extract(path, 3, _icon)


def menu_icon(path):
    """Export only bounded RGB/RGBA pixels. Never copy arbitrary PE data to the desktop."""
    image = embedded_icon(path)
    if not image or not image.startswith(PNG) or len(image) < 45:
        return
    header = image[16:29]
    width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", header)
    if (width != height or not 16 <= width <= 256 or depth != 8 or color not in (2, 6)
            or compression or filtering or interlace):
        return
    offset = 8
    compressed = bytearray()
    while offset + 12 <= len(image):
        size, kind = struct.unpack_from(">I4s", image, offset)
        end = offset + 8 + size
        if end + 4 > len(image) or zlib.crc32(image[offset + 4:end]) != struct.unpack_from(">I", image, end)[0]:
            return
        if kind == b"IDAT":
            compressed.extend(image[offset + 8:end])
        elif kind == b"IEND":
            if size or end + 4 != len(image):
                return
            break
        elif offset != 8 and not kind[0] & 32:
            return  # Unsupported critical chunk.
        offset = end + 4
    else:
        return
    stride = 1 + width * (3 if color == 2 else 4)
    expected = stride * height
    decoder = zlib.decompressobj()
    try:
        rows = decoder.decompress(compressed, expected + 1)
    except zlib.error:
        return
    if (len(rows) != expected or not decoder.eof or decoder.unused_data
            or any(value > 4 for value in rows[::stride])):
        return
    return PNG[:8] + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(rows, 2)) + _chunk(b"IEND", b"")


def window_pixels(path):
    """Convert the same validated menu artwork to EWMH's native ARGB words."""
    import array

    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib

    data = menu_icon(path)
    if not data:
        return None
    loader = GdkPixbuf.PixbufLoader.new_with_type("png")
    loader.set_size(64, 64)
    try:
        loader.write(data)
        loader.close()
    except GLib.Error:
        return None
    pix = loader.get_pixbuf()
    if pix.get_width() != 64 or pix.get_height() != 64:
        return None
    rgba = pix.add_alpha(False, 0, 0, 0)
    buf = rgba.get_pixels()
    pixels = array.array("I")
    for y in range(64):
        start = y * rgba.get_rowstride()
        for i in range(start, start + 256, 4):
            r, g, b, a = buf[i:i + 4]
            pixels.append(a << 24 | r << 16 | g << 8 | b)
    return pixels.tobytes()
