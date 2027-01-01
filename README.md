# Webtoon Page Turner

A small offline Python CLI that turns your own local ZIP/CBZ of long vertical comic images into a page-turn-friendly CBZ. It searches for blank or nearly uniform horizontal gutters before making a vertical cut, so panels are less likely to be split arbitrarily.

Developed with AI assistance as a practical companion to a personal comic-reading workflow. No web scraping, downloading, or hosted service is involved.

## Quick start

Requires Python 3.10 or newer and Pillow. From the project directory:

```bash
python -m pip install .
webtoon-page-turner scrolling.zip paginated.cbz
```

On Windows PowerShell, replace the filenames as needed. The output must be a new file ending in `.cbz`. Open it in any comic reader that accepts PNG-based CBZ archives, then select your preferred single-page or two-page mode.

For an editable development installation:

```bash
python -m pip install -e .
python -m webtoon_page_turner --help
python -m unittest discover -s tests -v
```

## What it does

- Reads local JPEG, PNG, WebP, and BMP images from a ZIP/CBZ without extracting archive paths.
- Naturally sorts filenames (e.g., page2 before page10); use `--archive-order` for archives that already encode an intentional entry order.
- Cuts each tall image vertically, preferring a roughly book-shaped page and verified nearly uniform horizontal bands.
- Preserves the entire decoded source width and every source row; never rotates, crops horizontally, resizes, or adds white margins. Output crops are saved as lossless RGB/RGBA PNGs.
- Where a suitable gutter cannot be found, places an overlapping hard cut by default and reports the number of these cuts.
- Leaves the input unchanged and refuses to overwrite an existing output file.

```bash
webtoon-page-turner scrolling.cbz book.cbz --aspect 1.6 --maximum 2.1 --overlap 0.15
webtoon-page-turner numbered.zip book.cbz --archive-order
```

## Tuning

| Flag | Default | Meaning |
|---|---:|---|
| `--aspect` | 1.55 | Preferred height relative to original width |
| `--minimum` | 0.80 | Preferred minimum height relative to width |
| `--maximum` | 2.30 | Preferred maximum height relative to width |
| `--overlap` | 0.12 | Repeated rows following a hard cut, relative to width |
| `--gutter-rows` | 16 | Minimum height in pixels for a uniform horizontal band |
| `--tolerance` | 12 | Maximum per-channel variation allowed in a gutter row |
| `--archive-order` | off | Preserve ZIP entry order instead of natural filename sorting |

The last page of an image may be shorter than the preferred minimum. Overlap can make an individual output page slightly taller than the maximum preference.

## Limitations and privacy

This is a geometric heuristic, not a panel detector or OCR system. A solid region inside artwork can resemble a gutter. A long uninterrupted panel or text balloon may still be divided; overlap repeats nearby rows instead of claiming the cut is safe. Inspect the result visually before archiving or deleting any original.

Each input image is handled independently, preserving its boundary and order. The tool does not reconstruct panels already split across separate source images, infer chapter boundaries, or rearrange the reading order beyond sorting. It does not remove watermarks, duplicate content, advertisements, or metadata pages. Animated/multi-frame images are rejected. EXIF orientation and source metadata are not applied or retained; palette, grayscale, and CMYK images are converted to RGB/RGBA for PNG output. JPEG's original compression loss cannot be reversed. Large archives may take time and PNG pages may use more disk space.

All processing is local; the project contains no comic images or personal reading data. Only convert material you are authorized to use.

## License

MIT — see [LICENSE](LICENSE).
