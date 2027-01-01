from __future__ import annotations

import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw

from webtoon_page_turner import Config, convert_archive, paginate


def stripes(width: int = 100, height: int = 400) -> Image.Image:
    image = Image.new("RGB", (width, height), color=(30, 40, 60))
    d = ImageDraw.Draw(image)
    for y in range(height):
        d.line((0, y, width // 2, y), fill=(y % 200, 45, 150))
        d.line((width - 4, y, width - 1, y), fill=(255, y % 255, 1))
    return image


def png(image: Image.Image) -> bytes:
    with io.BytesIO() as out:
        image.save(out, "PNG")
        return out.getvalue()


class PaginationTests(unittest.TestCase):
    def test_preserves_exact_rows_and_both_horizontal_edges(self):
        with stripes() as image:
            config = Config(aspect=1.2, minimum=0.7, maximum=1.4, overlap=0.15)
            pages = list(paginate(image, config))
            expected_start = 0
            try:
                self.assertGreater(len(pages), 1)
                self.assertTrue(any(p.hard_cut for p in pages))
                for page in pages:
                    self.assertEqual(page.image.width, image.width)
                    self.assertLessEqual(page.start, expected_start)
                    expected = image.crop((0, page.start, image.width, page.stop))
                    try:
                        self.assertEqual(expected.tobytes(), page.image.tobytes())
                    finally:
                        expected.close()
                    expected_start = page.stop
                self.assertEqual(expected_start, image.height)
                self.assertLess(pages[1].start, pages[0].stop)
            finally:
                for page in pages:
                    page.image.close()

    def test_cut_prefers_full_width_gutter(self):
        with stripes(100, 320) as image:
            ImageDraw.Draw(image).rectangle((0, 115, 99, 145), fill="white")
            pages = list(paginate(image, Config(aspect=1.3, minimum=0.8, maximum=1.5)))
            try:
                self.assertGreaterEqual(pages[0].stop, 115)
                self.assertLessEqual(pages[0].stop, 145)
                self.assertFalse(pages[0].hard_cut)
                self.assertEqual(pages[1].start, pages[0].stop)
            finally:
                for page in pages:
                    page.image.close()

    def test_short_page_and_rgba_preserved(self):
        with Image.new("RGBA", (100, 120), (9, 70, 110, 128)) as image:
            pages = list(paginate(image))
            self.assertEqual(len(pages), 1)
            with pages[0].image as page:
                self.assertEqual(page.size, image.size)
                self.assertEqual(page.tobytes(), image.tobytes())

    def test_invalid_config(self):
        with self.assertRaises(ValueError):
            Config(aspect=0.1)
        with self.assertRaises(ValueError):
            Config(overlap=0.9)


class ArchiveTests(unittest.TestCase):
    def test_conversion_natural_sort_no_overwrite_and_input_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.zip"
            output = Path(tmp) / "book.cbz"
            with ZipFile(source, "w") as archive:
                for filename, colour in (("page10.png", "blue"), ("page2.png", "red")):
                    with Image.new("RGB", (40, 40), colour) as im:
                        archive.writestr(filename, png(im))
                archive.writestr("notes.txt", "not an image")
            old_hash = hashlib.sha256(source.read_bytes()).digest()
            report = convert_archive(source, output)
            self.assertEqual(report.source_images, 2)
            self.assertEqual(report.pages, 2)
            self.assertEqual(report.source_rows, report.covered_rows)
            self.assertEqual(old_hash, hashlib.sha256(source.read_bytes()).digest())
            with ZipFile(output) as archive:
                self.assertEqual(archive.namelist(), ["0000001.png", "0000002.png"])
                self.assertIsNone(archive.testzip())
                with archive.open("0000001.png") as data, Image.open(data) as im:
                    self.assertEqual(im.getpixel((0, 0)), (255, 0, 0))
            with self.assertRaises(FileExistsError):
                convert_archive(source, output)

    def test_native_width_with_nonstandard_jpeg_dpi(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "dpi.zip"
            output = Path(tmp) / "book.cbz"
            with stripes(100, 330) as image, io.BytesIO() as raw:
                image.save(raw, format="JPEG", dpi=(61, 61), quality=95)
                source_bytes = raw.getvalue()
            with ZipFile(source, "w") as archive:
                archive.writestr("01.jpg", source_bytes)
            convert_archive(source, output, Config(overlap=0.0))
            with io.BytesIO(source_bytes) as raw, Image.open(raw) as original, ZipFile(output) as archive:
                y = 0
                for name in archive.namelist():
                    with archive.open(name) as png_file, Image.open(png_file) as page:
                        self.assertEqual(page.width, original.width)
                        with original.crop((0, y, original.width, y + page.height)) as expected:
                            self.assertEqual(page.tobytes(), expected.tobytes())
                        y += page.height
                self.assertEqual(y, original.height)

    def test_archive_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.zip"
            output = Path(tmp) / "book.cbz"
            with ZipFile(source, "w") as archive:
                for filename, colour in (("10.png", "blue"), ("1.png", "red")):
                    with Image.new("RGB", (40, 40), colour) as im:
                        archive.writestr(filename, png(im))
            convert_archive(source, output, Config(archive_order=True))
            with ZipFile(output) as archive:
                with archive.open("0000001.png") as data, Image.open(data) as im:
                    self.assertEqual(im.getpixel((0, 0)), (0, 0, 255))

    def test_invalid_image_does_not_leave_partial_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.zip"
            output = Path(tmp) / "book.cbz"
            with ZipFile(source, "w") as archive:
                with Image.new("RGB", (40, 40), "red") as im:
                    archive.writestr("01.png", png(im))
                archive.writestr("02.png", b"not an image")
            with self.assertRaises(OSError):
                convert_archive(source, output)
            self.assertFalse(output.exists())

    def test_no_entries_does_not_leave_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.zip"
            output = Path(tmp) / "book.cbz"
            with ZipFile(source, "w") as archive:
                archive.writestr("notes.txt", "not an image")
            with self.assertRaises(ValueError):
                convert_archive(source, output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
