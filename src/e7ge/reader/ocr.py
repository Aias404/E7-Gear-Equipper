"""Windows' built-in text recognition (Windows.Media.Ocr), English.

Chosen over RapidOCR after testing both on captures of the game: just as accurate on the item
details panel, about 40 times faster (about 15 ms against 550 ms), and it runs on Python 3.15,
which RapidOCR's engine (onnxruntime) doesn't support yet.
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass

_engine = None
_lock = threading.Lock()


@dataclass(frozen=True)
class Word:
    text: str
    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class Line:
    text: str
    words: tuple

    @property
    def x(self) -> float:
        return min(w.x for w in self.words)

    @property
    def y(self) -> float:
        return min(w.y for w in self.words)

    @property
    def right(self) -> float:
        return max(w.x + w.w for w in self.words)

    @property
    def cy(self) -> float:
        return sum(w.y + w.h / 2 for w in self.words) / len(self.words)


def _get_engine():
    global _engine
    if _engine is None:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
        _engine = OcrEngine.try_create_from_language(Language("en-US"))
        if _engine is None:
            from e7ge.reader import ReaderUnavailable
            raise ReaderUnavailable("Windows' English text recognition isn't installed. Add English under "
                                    "Settings → Time & language → Language & region.")
    return _engine


async def _recognize(bgr, scale: float):
    import cv2
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter

    if scale != 1:
        bgr = cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    h, w = bgr.shape[:2]
    bgra = cv2.cvtColor(bgr, cv2.COLOR_BGR2BGRA)
    writer = DataWriter()
    writer.write_bytes(bgra.tobytes())
    bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, w, h,
                                                    BitmapAlphaMode.PREMULTIPLIED)
    result = await _get_engine().recognize_async(bitmap)
    lines = []
    for line in result.lines:
        words = tuple(Word(wd.text, wd.bounding_rect.x / scale, wd.bounding_rect.y / scale,
                           wd.bounding_rect.width / scale, wd.bounding_rect.height / scale) for wd in line.words)
        if words:
            lines.append(Line(line.text, words))
    return lines, result.text_angle


def read(bgr, scale: float = 1.0) -> list:
    """Lines of text in a BGR image (numpy array). Positions are in the image's own pixels."""
    with _lock:  # one recognition at a time; the engine is shared
        return asyncio.run(_recognize(bgr, scale))[0]


def read_level(bgr, scales=(1.0, 1.5, 2.0)) -> list | None:
    """Like `read`, but only a reading Windows took as level: on a busy picture (the title screen, live
    2026-12-24) it can guess the text is tilted (15–24°), and then every position is wrong. The first scale
    read level wins; None = none was."""
    for scale in scales:
        with _lock:
            lines, angle = asyncio.run(_recognize(bgr, scale))
        if angle is None or abs(angle) < 1:
            return lines
    return None
