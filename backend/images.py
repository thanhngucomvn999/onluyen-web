# -*- coding: utf-8 -*-
"""Ảnh trong đề, chỉ dùng để HIỂN THỊ cho người dùng: kiểm tra, nén (nếu có Pillow), loại ảnh trùng."""
import base64
import binascii
import hashlib
import io
import re
from typing import Dict, Optional

MAX_IMAGE_BYTES = 3 * 1024 * 1024      # ảnh sau xử lý lớn hơn mức này thì bỏ
MAX_TOTAL_BYTES = 15 * 1024 * 1024     # tổng ảnh của một đề
RECOMPRESS_ABOVE = 300 * 1024          # chỉ nén ảnh lớn hơn mức này
MAX_DIMENSION = 1280                   # cạnh dài tối đa (px)

_DATA = re.compile(r"^data:image/(png|jpe?g|gif|webp);base64,(.+)$", re.I | re.S)
_FMT = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "webp": "WEBP"}

try:  # Pillow là tuỳ chọn: thiếu thì chỉ kiểm tra + loại trùng
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None


def _decode(uri: str):
    m = _DATA.match((uri or "").strip())
    if not m:
        return None
    try:
        return m.group(1).lower(), base64.b64decode(re.sub(r"\s+", "", m.group(2)), validate=True)
    except (binascii.Error, ValueError):
        return None


def _shrink(fmt: str, raw: bytes) -> bytes:
    """Thu nhỏ / nén lại cùng định dạng; chỉ dùng kết quả nếu nhẹ hơn bản gốc."""
    pil_fmt = _FMT.get(fmt)
    if Image is None or pil_fmt is None or len(raw) <= RECOMPRESS_ABOVE:
        return raw
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
        if max(im.size) > MAX_DIMENSION:
            im.thumbnail((MAX_DIMENSION, MAX_DIMENSION))
        buf = io.BytesIO()
        if pil_fmt == "JPEG":
            im.convert("RGB").save(buf, "JPEG", quality=85, optimize=True)
        elif pil_fmt == "PNG":
            im.save(buf, "PNG", optimize=True)
        else:
            im.save(buf, "WEBP", quality=85)
        out = buf.getvalue()
        return out if len(out) < len(raw) else raw
    except Exception:
        return raw


def optimize(uri: str) -> Optional[str]:
    """data URI -> data URI đã kiểm tra / nén; None nếu hỏng hoặc quá lớn."""
    dec = _decode(uri)
    if not dec:
        return None
    fmt, raw = dec
    raw = _shrink(fmt, raw)
    if len(raw) > MAX_IMAGE_BYTES:
        return None
    mime = "jpeg" if fmt == "jpg" else fmt
    return "data:image/%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii"))


class ImageStore:
    """Gom ảnh của một đề: mỗi ảnh chỉ gửi 1 lần, câu hỏi tham chiếu bằng id."""

    def __init__(self):
        self.items: Dict[str, str] = {}
        self._seen: Dict[str, Optional[str]] = {}
        self._total = 0

    def add(self, uri: str) -> Optional[str]:
        key = hashlib.sha1((uri or "").encode("utf-8")).hexdigest()[:12]
        if key in self._seen:
            return self._seen[key]
        opt = optimize(uri)
        if opt is None or self._total + len(opt) > MAX_TOTAL_BYTES:
            self._seen[key] = None
            return None
        iid = hashlib.sha1(opt.encode("utf-8")).hexdigest()[:12]
        if iid not in self.items:
            self.items[iid] = opt
            self._total += len(opt)
        self._seen[key] = iid
        return iid
