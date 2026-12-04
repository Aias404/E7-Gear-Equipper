"""Reads one line of text at a known place: RapidOCR's text recognition model, run by OpenCV.

Used for the small numbers under the squares of the gear list ("525", "65%"). Tested on
captures of the game: Windows' OCR drops most values with a % sign, RapidOCR read every one.
RapidOCR's own package can't be installed on Python 3.15 (onnxruntime and pyclipper have no
3.15 builds yet), but its recognition model is a plain ONNX file that OpenCV runs itself.

The model (PP-OCRv6 small, from PaddleOCR, Apache 2.0) is downloaded once from RapidOCR's
model host into the app's cache and checked against its published SHA-256.
"""

from __future__ import annotations

import hashlib
import threading
import urllib.request

MODEL_URL = ("https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/rec/"
             "PP-OCRv6_rec_small.onnx")
MODEL_SHA256 = "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884"
MODEL_FILE = "PP-OCRv6_rec_small.onnx"
HEIGHT = 48
WIDTH = 320  # fixed input width; longer lines are squeezed to fit

_lock = threading.Lock()
_net = None
_chars = None


def model_path():
    from e7ge.gamedata import _cache_dir
    return _cache_dir() / "models" / MODEL_FILE


def _download() -> bytes:
    from e7ge import __version__
    req = urllib.request.Request(MODEL_URL, headers={"User-Agent": f"e7-gear-equipper/{__version__}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def ensure_model(download=_download):
    """The model file, downloaded first if needed. Raises ReaderUnavailable if that fails."""
    from e7ge.reader import ReaderUnavailable
    path = model_path()
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == MODEL_SHA256:
        return path
    try:
        data = download()
    except OSError as e:
        raise ReaderUnavailable(f"Couldn't download the text recognition model ({e}). Check the internet "
                                "connection and try again.") from None
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise ReaderUnavailable("The downloaded text recognition model isn't the expected file, so it wasn't used.")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


# --- the character list, stored in the ONNX file's metadata ---

def _varint(data: bytes, pos: int):
    shift = value = 0
    while True:
        b = data[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        if b < 0x80:
            return value, pos
        shift += 7


def _fields(data: bytes):
    """(field number, wire type, value) of one protobuf message, without nesting."""
    pos = 0
    while pos < len(data):
        key, pos = _varint(data, pos)
        num, wire = key >> 3, key & 7
        if wire == 0:
            value, pos = _varint(data, pos)
        elif wire == 1:
            value, pos = data[pos:pos + 8], pos + 8
        elif wire == 2:
            n, pos = _varint(data, pos)
            value, pos = data[pos:pos + n], pos + n
        elif wire == 5:
            value, pos = data[pos:pos + 4], pos + 4
        else:
            raise ValueError("unsupported protobuf wire type")
        yield num, wire, value


def onnx_metadata(data: bytes) -> dict:
    """ModelProto.metadata_props (field 14: key = 1, value = 2)."""
    out = {}
    for num, wire, value in _fields(data):
        if num == 14 and wire == 2:
            entry = {n: v for n, w, v in _fields(value) if w == 2}
            out[entry.get(1, b"").decode("utf-8")] = entry.get(2, b"").decode("utf-8")
    return out


def _load():
    global _net, _chars
    if _net is None:
        import cv2
        path = ensure_model()
        data = path.read_bytes()
        chars = onnx_metadata(data).get("character", "").splitlines()
        if not chars:
            from e7ge.reader import ReaderUnavailable
            raise ReaderUnavailable("The text recognition model has no character list.")
        _chars = ["<blank>"] + chars + [" "]
        _net = cv2.dnn.readNetFromONNX(str(path))
    return _net, _chars


def decode(scores, chars) -> tuple:
    """CTC greedy decoding: best character per step, repeats merged, blanks (0) dropped."""
    idx = scores.argmax(axis=1)
    best = scores.max(axis=1)
    text, conf, last = [], [], 0
    for i, p in zip(idx, best):
        if i != last and i != 0 and i < len(chars):
            text.append(chars[i])
            conf.append(float(p))
        last = i
    return "".join(text), (sum(conf) / len(conf) if conf else 0.0)


def read_line(bgr) -> tuple:
    """(text, confidence 0-1) of a crop holding one line of text."""
    import cv2
    import numpy as np
    h, w = bgr.shape[:2]
    if h < 4 or w < 4:
        return "", 0.0
    bgr = cv2.copyMakeBorder(bgr, 4, 4, 4, 4, cv2.BORDER_REPLICATE)
    h, w = bgr.shape[:2]
    width = min(WIDTH, max(16, int(round(HEIGHT * w / h))))
    x = cv2.resize(bgr, (width, HEIGHT), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255.0
    # Always the same input size, padded with zeros on the right as PaddleOCR does: OpenCV's DNN
    # crashes the whole process when the input gets wider than in an earlier run.
    blob = np.zeros((1, 3, HEIGHT, WIDTH), np.float32)
    blob[0, :, :, :width] = ((x - 0.5) / 0.5).transpose(2, 0, 1)
    with _lock:
        net, chars = _load()
        net.setInput(blob)
        scores = net.forward()[0]
    return decode(scores, chars)
