"""PE artwork is optional even for truncated or inconsistent resources."""

import struct
import unittest
import zlib

from support import Case, pe

from winharbor import diagnostics
from winharbor.apps import discovered_name
from winharbor.common import inspect_file
from winharbor.icons import PNG, _bitmap, _chunk, embedded_icon, menu_icon
from winharbor.pe_resources import DIRECTORY, description


def specimen(path, x64, *, width=64, length=80, offset=128):
    raw = bytearray(pe(path, x64=x64).read_bytes())
    rva = 0x2000
    struct.pack_into("<II", raw, 104 + (112 if x64 else 96) + 16, rva, 512)
    struct.pack_into("<III", raw, 104 + (240 if x64 else 224) + 12, rva, 512, 512)
    for index, key in enumerate((3, 1, 1041)):
        pos = index * 24
        child = (pos + 24) | DIRECTORY if index < 2 else 72
        struct.pack_into("<HHII", raw, 512 + pos + 12, 0, 1, key, child)
    struct.pack_into("<II", raw, 512 + 72, rva + offset, length)
    header = PNG + struct.pack(">II", width, width)
    raw[640:640 + len(header)] = header
    path.write_bytes(raw)
    return bytes(raw[640:640 + length])


class Artwork(Case):
    def test_pe32_and_pe32plus_resources_and_invalidation(self):
        for x64 in (True, False):
            with self.subTest(x64=x64):
                self.assertEqual(specimen(self.exe, x64), embedded_icon(self.exe))
                self.exe.write_bytes(b"truncated")
                self.assertIsNone(embedded_icon(self.exe))

    def test_ignore_links_directories_and_untrusted_sizes(self):
        self.assertIsNone(embedded_icon(self.home))
        self.assertIsNone(embedded_icon(self.exe))
        alt = self.home / "リンク.exe"
        alt.symlink_to(self.exe)
        specimen(self.exe, True)
        self.assertIsNone(embedded_icon(alt))
        for kwargs in ({"width": 0}, {"width": 1024}, {"length": 600}, {"length": 0xFFFFFFFF},
                       {"offset": -1}, {"offset": 0x7FFFFFFF}):
            with self.subTest(**kwargs):
                specimen(self.exe, True, **kwargs)
                self.assertIsNone(embedded_icon(self.exe))

    def test_legacy_icons_in_both_pixel_formats_and_mask_bounds(self):
        for depth in (24, 32):
            size = 16
            stride = size * depth // 8
            data = struct.pack("<IiiHHIIIIII", 40, size, size * 2, 1, depth, 0, 0, 0, 0, 0, 0)
            data += (b"\x19\x25\x30\xff"[:depth // 8] * size) * size + bytes(4 * size)
            specimen(self.exe, False, length=len(data))
            raw = bytearray(self.exe.read_bytes())
            struct.pack_into("<I", raw, 104 + 96 + 20, 128 + len(data))
            struct.pack_into("<I", raw, 104 + 224 + 16, 128 + len(data))
            raw[640:] = data
            self.exe.write_bytes(raw)
            result = embedded_icon(self.exe)
            self.assertTrue(result.startswith(PNG))
            payload = result.index(b"IDAT") + 4
            pixels = zlib.decompress(result[payload:])
            self.assertEqual(pixels, (b"\0" + b"\x30\x25\x19\xff" * size) * size)
            self.exe.write_bytes(raw[:640 + 40 + stride * (size - 1)])
            self.assertIsNone(embedded_icon(self.exe))

    def test_indexed_icons_use_the_palette_high_bits_row_padding_and_mask(self):
        size = 17
        for depth in (1, 4, 8):
            with self.subTest(depth=depth):
                colors = 0 if depth == 4 else 2
                header = struct.pack("<IiiHHIIIIII", 40, size, size * 2, 1, depth, 0, 0, 0, 0, colors, 0)
                palette = b"\x30\x20\x10\xff\x60\x50\x40\x00".ljust(4 * (colors or 1 << depth), b"\0")
                stride = ((size * depth + 31) // 32) * 4
                color = bytearray(stride * size)
                color[-stride] = 1 << (8 - depth)
                mask = bytearray(4 * size)
                mask[-4] = 0x40
                data = header + palette + color + mask
                encoded = _bitmap(data, size, depth)
                pixels = zlib.decompress(encoded[encoded.index(b"IDAT") + 4:])
                self.assertEqual(pixels[:13], b"\0\x40\x50\x60\xff\x10\x20\x30\0\x10\x20\x30\xff")
                self.assertEqual(pixels[-4:], b"\x10\x20\x30\xff")
                self.assertIsNone(_bitmap(data[:-1], size, depth))
                self.assertIsNone(_bitmap(data[:32] + b"\xff" * 4 + data[36:], size, depth))
                if depth == 8:
                    color[0] = 2
                    self.assertIsNone(_bitmap(header + palette + color + mask, size, depth))

    def test_first_group_chooses_application_icon_over_an_unrelated_larger_document_icon(self):
        raw = bytearray(pe(self.exe).read_bytes())
        base, rva = 512, 0x2000
        struct.pack_into("<II", raw, 104 + 112 + 16, rva, 512)
        struct.pack_into("<III", raw, 104 + 240 + 12, rva, 512, base)

        def directory(start, entries):
            struct.pack_into("<H", raw, base + start + 14, len(entries))
            for index, (key, child) in enumerate(entries):
                struct.pack_into("<II", raw, base + start + 16 + index * 8, key, child)

        directory(0, [(3, 32 | DIRECTORY), (14, 64 | DIRECTORY)])
        directory(32, [(7, 96 | DIRECTORY), (8, 120 | DIRECTORY)])
        directory(64, [(101, 144 | DIRECTORY)])
        for index in range(3):
            directory(96 + 24 * index, [(1041, 168 + index * 16)])
            struct.pack_into("<II", raw, base + 168 + 16 * index, rva + 224 + index * 80, 80 if index < 2 else 20)
        for i, size in enumerate((128, 32)):
            start = base + 224 + i * 80
            raw[start:start + 24] = PNG + struct.pack(">II", size, size)
        struct.pack_into("<HHH12xH", raw, base + 384, 0, 1, 1, 8)
        self.exe.write_bytes(raw)
        self.assertEqual(embedded_icon(self.exe), bytes(raw[base + 304:base + 384]))
        struct.pack_into("<H", raw, base + 384 + 18, 65535)
        self.exe.write_bytes(raw)
        self.assertIsNone(embedded_icon(self.exe))

    def test_version_information_is_only_a_display_hint(self):
        def block(key, content=b"", value=""):
            header = bytearray(6) + (key + "\0").encode("utf-16le")
            header += bytes(-len(header) % 4)
            data = (value + "\0").encode("utf-16le") if value else b""
            header.extend(data + content)
            struct.pack_into("<HHH", header, 0, len(header), len(data) // 2, 1)
            return header

        for title in ("CrystalDiskMark Setup", "CrystalDiskMark", "untrusted\ntext", "x" * 256):
            info = block("FileDescription", value=title)
            version = block("VS_VERSION_INFO", block("StringFileInfo", block("041104b0", info)))
            specimen(self.exe, True, length=len(version))
            raw = bytearray(self.exe.read_bytes())
            struct.pack_into("<I", raw, 528, 16)
            struct.pack_into("<I", raw, 104 + 112 + 20, 128 + len(version))
            struct.pack_into("<I", raw, 104 + 240 + 16, 128 + len(version))
            raw[640:] = version
            self.exe.write_bytes(raw)
            file = inspect_file(self.exe)
            self.assertEqual("アプリ Test", file.title)
            self.assertEqual("setup" if "Setup" in title else "exe", diagnostics.kind(file))
            if title.endswith("Setup"):
                self.assertEqual("CrystalDiskMark", diagnostics.installer_product(self.exe))
            elif title == "CrystalDiskMark":
                self.assertEqual(title, discovered_name(file))
            else:
                self.assertEqual("", description(self.exe))
            raw[640:642] = b"\0\0"
            self.exe.write_bytes(raw)
            self.assertEqual("", description(self.exe))

    def test_shortcut_reencodes_only_bounded_image_data(self):
        header = struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0)
        rows = bytes(16 * 65)
        start = PNG[:8] + _chunk(b"IHDR", header)
        end = _chunk(b"IEND", b"")

        def read(blob):
            specimen(self.exe, True, width=16, length=len(blob))
            with self.exe.open("r+b") as stream:
                stream.seek(640)
                stream.write(blob)
            return menu_icon(self.exe)

        pixels = _chunk(b"IDAT", zlib.compress(rows))
        meta = _chunk(b"tEXt", b"not\0included")
        self.assertEqual(start + _chunk(b"IDAT", zlib.compress(rows, 2)) + end,
                         read(start + meta + pixels + end))
        self.assertIsNone(read(start + pixels + end + b"trailing"))
        self.assertIsNone(read(start + pixels + end[:-1] + b"\0"))
        self.assertIsNone(read(start + pixels))
        self.assertIsNone(read(start + _chunk(b"IDAT", zlib.compress(rows * 10)) + end))
        self.assertIsNone(read(start + _chunk(b"IDAT", zlib.compress(b"\5" + rows[1:])) + end))
        self.assertIsNone(read(start + _chunk(b"IDAT", b"malformed") + end))

    def test_resource_table_limit_and_loop(self):
        specimen(self.exe, True)
        raw = bytearray(self.exe.read_bytes())
        struct.pack_into("<I", raw, 512 + 20, DIRECTORY)
        self.exe.write_bytes(raw)
        self.assertIsNone(embedded_icon(self.exe))
        struct.pack_into("<H", raw, 512 + 14, 65535)
        self.exe.write_bytes(raw)
        self.assertIsNone(embedded_icon(self.exe))


if __name__ == "__main__":
    unittest.main()
