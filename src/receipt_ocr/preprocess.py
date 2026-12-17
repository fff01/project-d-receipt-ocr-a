"""Convert receipt PDFs/JPGs to OCR-ready images.

The original source files are never modified. PDFs are rendered at 220 DPI by
default, which gave the best trade-off between small text legibility and CPU
memory use in the 20-receipt evaluation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import fitz
from PIL import Image, ImageEnhance, ImageOps


@dataclass(frozen=True)
class PreparedImage:
    image: Image.Image
    page_count: int
    source_type: str
    original_size: tuple[int, int]
    final_size: tuple[int, int]


def _fit_max_side(image: Image.Image, max_side: int) -> Image.Image:
    width, height = image.size
    longest = max(width, height)
    if longest <= max_side:
        return image
    scale = max_side / longest
    return image.resize(
        (max(1, round(width * scale)), max(1, round(height * scale))),
        Image.Resampling.LANCZOS,
    )


def _render_pdf_first_page(path: Path, dpi: int) -> tuple[Image.Image, int]:
    with fitz.open(path) as document:
        if document.page_count == 0:
            raise ValueError(f"PDF has no pages: {path}")
        page = document[0]
        matrix = fitz.Matrix(dpi / 72.0, dpi / 72.0)
        pixmap = page.get_pixmap(matrix=matrix, alpha=False)
        image = Image.frombytes(
            "RGB",
            (pixmap.width, pixmap.height),
            pixmap.samples,
        )
        return image, document.page_count


def _open_raster(path: Path) -> Image.Image:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        if image.mode in ("RGBA", "LA") or (
            image.mode == "P" and "transparency" in image.info
        ):
            rgba = image.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, "white")
            canvas.paste(rgba, mask=rgba.getchannel("A"))
            return canvas
        return image.convert("RGB")


def prepare_receipt_image(
    source_path: str | Path,
    *,
    dpi: int = 220,
    max_side: int = 2400,
) -> PreparedImage:
    """Load the first page/image, apply EXIF rotation, cap size and return RGB."""

    path = Path(source_path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        image, pages = _render_pdf_first_page(path, dpi=dpi)
        source_type = "pdf"
    elif suffix in {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}:
        image = _open_raster(path)
        pages = 1
        source_type = "image"
    else:
        raise ValueError(f"Unsupported receipt format: {path}")

    original_size = image.size
    image = _fit_max_side(image.convert("RGB"), max_side=max_side)
    return PreparedImage(
        image=image,
        page_count=pages,
        source_type=source_type,
        original_size=original_size,
        final_size=image.size,
    )


def enhance_for_ocr(image: Image.Image) -> Image.Image:
    """Mild grayscale enhancement used only as a fallback for difficult images."""

    gray = ImageOps.grayscale(image)
    gray = ImageOps.autocontrast(gray, cutoff=(1, 1))
    enhanced = ImageEnhance.Sharpness(gray).enhance(1.35)
    return ImageEnhance.Contrast(enhanced).enhance(1.08).convert("RGB")


def save_png(image: Image.Image, destination: str | Path) -> Path:
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, format="PNG", optimize=True)
    return target

