"""Thin, serializable wrapper around RapidOCR."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import time
from typing import Any

import numpy as np
from PIL import Image


@dataclass
class OcrSegment:
    index: int
    text: str
    score: float
    box: list[list[float]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class OcrResult:
    segments: list[OcrSegment]
    engine: str
    elapsed_seconds: float

    @property
    def texts(self) -> list[str]:
        return [segment.text for segment in self.segments]

    @property
    def average_score(self) -> float:
        if not self.segments:
            return 0.0
        return sum(segment.score for segment in self.segments) / len(self.segments)

    @property
    def minimum_score(self) -> float:
        if not self.segments:
            return 0.0
        return min(segment.score for segment in self.segments)

    def full_text(self) -> str:
        return "\n".join(self.texts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "elapsed_seconds": self.elapsed_seconds,
            "segment_count": len(self.segments),
            "average_score": self.average_score,
            "minimum_score": self.minimum_score,
            "segments": [segment.to_dict() for segment in self.segments],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OcrResult":
        return cls(
            segments=[OcrSegment(**row) for row in data["segments"]],
            engine=data["engine"],
            elapsed_seconds=float(data["elapsed_seconds"]),
        )


class RapidOcrEngine:
    """Reusable ONNX-based RapidOCR engine.

    RapidOCR 3.10.1 uses bundled PP-OCRv6 small detection/recognition models by
    default, so no API key or network access is required after installation.
    """

    ENGINE_LABEL = "RapidOCR 3.10.1 / PP-OCRv6-small / ONNX Runtime"

    def __init__(self) -> None:
        from rapidocr import RapidOCR

        self._engine = RapidOCR()

    def recognize(self, image: Image.Image) -> OcrResult:
        rgb = np.asarray(image.convert("RGB"))
        # RapidOCR follows OpenCV's BGR convention.
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        started = time.perf_counter()
        raw = self._engine(bgr)
        elapsed = time.perf_counter() - started

        texts = tuple(getattr(raw, "txts", None) or ())
        scores = tuple(getattr(raw, "scores", None) or ())
        boxes = getattr(raw, "boxes", None)
        segments: list[OcrSegment] = []
        for index, text in enumerate(texts):
            box = [] if boxes is None else np.asarray(boxes[index]).round(3).tolist()
            score = float(scores[index]) if index < len(scores) else 0.0
            segments.append(
                OcrSegment(
                    index=index,
                    text=str(text).strip(),
                    score=score,
                    box=box,
                )
            )
        return OcrResult(
            segments=segments,
            engine=self.ENGINE_LABEL,
            elapsed_seconds=round(elapsed, 4),
        )

