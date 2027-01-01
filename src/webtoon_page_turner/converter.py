"""Gutter-aware image pagination and safe, local ZIP-to-CBZ conversion."""

from __future__ import annotations

import re
import shutil
import tempfile
import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Iterator
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from PIL import Image

_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@dataclass(frozen=True)
class Config:
    """Page heights are measured in units of the source image width."""

    aspect: float = 1.55
    minimum: float = 0.80
    maximum: float = 2.30
    overlap: float = 0.12
    gutter_rows: int = 16
    tolerance: int = 12
    archive_order: bool = False

    def __post_init__(self) -> None:
        if not 0.25 <= self.minimum <= self.aspect <= self.maximum <= 6:
            raise ValueError("require 0.25 <= minimum <= aspect <= maximum <= 6")
        if not 0 <= self.overlap < self.minimum:
            raise ValueError("overlap must be nonnegative and less than minimum")
        if not 2 <= self.gutter_rows <= 1024:
            raise ValueError("gutter_rows must be between 2 and 1024")
        if not 0 <= self.tolerance <= 64:
            raise ValueError("tolerance must be between 0 and 64")


@dataclass(frozen=True)
class Page:
    image: Image.Image
    start: int
    stop: int
    hard_cut: bool


@dataclass(frozen=True)
class ConversionReport:
    source_images: int
    pages: int
    hard_cuts: int
    source_rows: int
    covered_rows: int


def _natural_key(name: str) -> tuple[tuple[int, object], ...]:
    return tuple(
        (1, int(part)) if part.isdigit() else (0, part.casefold())
        for part in re.split(r"([0-9]+)", name)
    )


def _image_members(archive: ZipFile, archive_order: bool) -> list[ZipInfo]:
    candidates = []
    for member in archive.infolist():
        path = PurePosixPath(member.filename.replace("\\", "/"))
        if member.is_dir() or any(
            part == "__MACOSX" or part.startswith(".") for part in path.parts
        ):
            continue
        if path.suffix.lower() in _EXTENSIONS:
            candidates.append(member)
    if not archive_order:
        candidates.sort(key=lambda member: _natural_key(member.filename))
    if not candidates:
        raise ValueError("archive contains no supported raster images")
    return candidates


def _uniform_rows(image: Image.Image, config: Config) -> list[tuple[int, int]]:
    """Find nearly solid full-width bands, with no horizontal downsampling.

    Each accepted band stays within the specified per-channel range both across
    its width and across its height. A single stray mark can break a band.
    """
    width, height = image.size
    bands: list[tuple[int, int]] = []
    start: int | None = None
    band_extrema: tuple[tuple[int, int], ...] | None = None

    def finish(end: int) -> None:
        nonlocal start, band_extrema
        if start is not None and end - start >= config.gutter_rows:
            bands.append((start, end))
        start = None
        band_extrema = None

    for y in range(height):
        with image.crop((0, y, width, y + 1)) as row:
            extrema = row.getextrema()
        if any(hi - lo > config.tolerance for lo, hi in extrema):
            finish(y)
            continue
        if band_extrema is not None:
            merged = tuple(
                (min(lo, prior_lo), max(hi, prior_hi))
                for (lo, hi), (prior_lo, prior_hi) in zip(extrema, band_extrema)
            )
            if all(hi - lo <= config.tolerance for lo, hi in merged):
                band_extrema = merged
                continue
            finish(y)
        start = y
        band_extrema = extrema
    finish(height)
    return bands


def _canonical(image: Image.Image) -> Image.Image:
    """Use RGB/RGBA for lossless output of visible decoded pixel values."""
    if image.mode in {"RGB", "RGBA"}:
        return image.copy()
    alpha = "A" in image.getbands() or "transparency" in image.info
    return image.convert("RGBA" if alpha else "RGB")


def paginate(image: Image.Image, config: Config = Config()) -> Iterator[Page]:
    """Yield native-width pages and source row ranges, with optional overlap.

    The caller owns each yielded page image. Input pixels are not modified.
    A hard cut marks a boundary lacking a suitable uniform-band gutter.
    """
    canonical = _canonical(image)
    try:
        width, height = canonical.size
        minimum = max(1, round(width * config.minimum))
        target = max(minimum, round(width * config.aspect))
        maximum = max(target, round(width * config.maximum))
        repeated_rows = min(minimum - 1, round(width * config.overlap))
        bands = _uniform_rows(canonical, config) if height > maximum else []
        previous = 0
        overlap = 0
        while previous < height:
            remaining = height - previous
            hard = False
            if remaining <= maximum:
                end = height
            else:
                low = previous + minimum
                high = min(previous + maximum, height - 1)
                desired = previous + target
                # Avoid a very short final page if possible.
                high = min(high, max(low, height - max(1, minimum // 2)))
                choices = []
                for begin, finish in bands:
                    # Keep the cut inside a verified band, not on its edge.
                    lower = max(low, begin + 1)
                    upper = min(high, finish - 1)
                    if lower <= upper:
                        center = (lower + upper) // 2
                        choices.append(center)
                if choices:
                    end = min(choices, key=lambda point: (abs(point - desired), point))
                else:
                    hard = True
                    end = min(desired, high)
            start = previous - overlap
            result = canonical.crop((0, start, width, end))
            yield Page(result, start, end, hard)
            previous = end
            overlap = repeated_rows if hard else 0
    finally:
        canonical.close()


def convert_archive(
    source: str | Path,
    output: str | Path,
    config: Config = Config(),
) -> ConversionReport:
    """Read a ZIP/CBZ and create a separate CBZ with lossless PNG pages."""
    source, output = Path(source), Path(output)
    if source.resolve() == output.resolve():
        raise ValueError("source and output must be different files")
    if output.suffix.lower() != ".cbz":
        raise ValueError("output filename must end in .cbz")
    if output.exists():
        raise FileExistsError(f"output already exists: {output}")
    if not source.is_file():
        raise FileNotFoundError(f"source does not exist: {source}")
    if source.suffix.lower() not in {".zip", ".cbz"}:
        raise ValueError("source filename must end in .zip or .cbz")
    pages = hard_cuts = rows_in = rows_out = 0
    # Do not write a partially converted archive to the final destination.
    # ZIP entries are decoded in memory; never extract paths from the archive.
    with tempfile.TemporaryFile(dir=output.parent) as temp:
        with ZipFile(source, "r") as archive, ZipFile(temp, "w", ZIP_STORED) as result:
            members = _image_members(archive, config.archive_order)
            for member in members:
                # Limit individual uncompressed archive members to reduce risk
                # from malicious archives. Pillow separately guards pixel count.
                if member.file_size > 512 * 1024 * 1024:
                    raise ValueError(f"image member exceeds 512 MiB: {member.filename}")
                with archive.open(member) as stream, warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with BytesIO(stream.read()) as data, Image.open(data) as image:
                        if getattr(image, "n_frames", 1) != 1:
                            raise ValueError(f"animated/multi-frame image not supported: {member.filename}")
                        image.load()
                        rows_in += image.height
                        coverage = 0
                        for page in paginate(image, config):
                            try:
                                if page.start > coverage:
                                    raise RuntimeError(f"internal gap in coverage: {member.filename}")
                                coverage = max(coverage, page.stop)
                                pages += 1
                                hard_cuts += page.hard_cut
                                with BytesIO() as buffer:
                                    page.image.save(buffer, format="PNG")
                                    result.writestr(f"{pages:07d}.png", buffer.getvalue())
                            finally:
                                page.image.close()
                        if coverage != image.height:
                            raise RuntimeError(f"incomplete coverage: {member.filename}")
                        rows_out += coverage
        temp.seek(0)
        # Exclusive creation prevents races or accidental overwrites. Remove an
        # incomplete output only if this process created it.
        created = False
        try:
            with output.open("xb") as final:
                created = True
                shutil.copyfileobj(temp, final)
        except BaseException:
            if created:
                output.unlink(missing_ok=True)
            raise
    return ConversionReport(len(members), pages, hard_cuts, rows_in, rows_out)
