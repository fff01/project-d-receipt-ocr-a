"""End-to-end preprocessing, OCR, fallback enhancement and field extraction."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .field_extractor import (
    ExtractionResult,
    extract_fields,
    extraction_quality,
)
from .ocr_engine import OcrResult, RapidOcrEngine
from .preprocess import PreparedImage, enhance_for_ocr, prepare_receipt_image, save_png


@dataclass
class ReceiptProcessingResult:
    prepared: PreparedImage
    image_path: Path
    selected_variant: str
    selected_ocr: OcrResult
    selected_extraction: ExtractionResult
    attempts: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "image": {
                "path": str(self.image_path).replace("\\", "/"),
                "source_type": self.prepared.source_type,
                "pdf_page_count": self.prepared.page_count,
                "original_size": list(self.prepared.original_size),
                "final_size": list(self.prepared.final_size),
            },
            "selected_variant": self.selected_variant,
            "selected_ocr": self.selected_ocr.to_dict(),
            "selected_extraction": self.selected_extraction.to_dict(),
            "attempts": self.attempts,
        }


def process_receipt(
    source_path: str | Path,
    image_output: str | Path,
    *,
    engine: RapidOcrEngine,
    run_enhanced_fallback: bool = True,
    dpi: int = 220,
    max_side: int = 2400,
) -> ReceiptProcessingResult:
    prepared = prepare_receipt_image(
        source_path,
        dpi=dpi,
        max_side=max_side,
    )
    image_path = save_png(prepared.image, image_output)

    original_ocr = engine.recognize(prepared.image)
    original_extract = extract_fields(original_ocr)
    original_quality = extraction_quality(original_extract, original_ocr)
    attempts: list[dict[str, Any]] = [
        {
            "variant": "original",
            "quality_score": original_quality,
            "ocr": original_ocr.to_dict(),
            "extraction": original_extract.to_dict(),
        }
    ]

    selected_variant = "original"
    selected_ocr = original_ocr
    selected_extraction = original_extract
    selected_quality = original_quality

    if run_enhanced_fallback:
        enhanced_image = enhance_for_ocr(prepared.image)
        enhanced_ocr = engine.recognize(enhanced_image)
        enhanced_extract = extract_fields(enhanced_ocr)
        enhanced_quality = extraction_quality(enhanced_extract, enhanced_ocr)
        attempts.append(
            {
                "variant": "enhanced_gray",
                "quality_score": enhanced_quality,
                "ocr": enhanced_ocr.to_dict(),
                "extraction": enhanced_extract.to_dict(),
            }
        )
        if enhanced_quality > original_quality + 0.01:
            selected_variant = "enhanced_gray"
            selected_ocr = enhanced_ocr
            selected_extraction = enhanced_extract

    return ReceiptProcessingResult(
        prepared=prepared,
        image_path=image_path,
        selected_variant=selected_variant,
        selected_ocr=selected_ocr,
        selected_extraction=selected_extraction,
        attempts=attempts,
    )


def load_ocr_result_from_processing_file(data: dict[str, Any]) -> OcrResult:
    return OcrResult.from_dict(data["selected_ocr"])

