# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Miniaturas JPEG para el explorador de carpetas (con caché LRU por (ruta, mtime, tamaño))."""
import os
import threading
from collections import OrderedDict

import numpy as np

from . import codecs

_cache = OrderedDict()
_lock = threading.Lock()
MAX_ENTRIES = 512


def _encode_jpeg(rgb_u8, quality=80):
    if codecs.HAS_CV2:
        ok, buf = codecs.cv2.imencode(".jpg", codecs.cv2.cvtColor(rgb_u8, codecs.cv2.COLOR_RGB2BGR),
                                      [codecs.cv2.IMWRITE_JPEG_QUALITY, quality])
        return buf.tobytes()
    import io
    from PIL import Image
    bio = io.BytesIO()
    Image.fromarray(rgb_u8).save(bio, format="JPEG", quality=quality)
    return bio.getvalue()


def thumbnail(path, size=192):
    """Bytes JPEG de la miniatura de `path` (PNG/JPG/EXR). Los EXR se muestran lineal->sRGB."""
    st = os.stat(path)
    key = (os.path.normcase(path), int(st.st_mtime), int(st.st_size), int(size))
    with _lock:
        data = _cache.get(key)
        if data is not None:
            _cache.move_to_end(key)
            return data
    ext = path.lower().rsplit(".", 1)[-1]
    if ext == "exr":
        arr, _ = codecs.decode_exr(path)
        rgb = codecs.to_uint8_preview(arr, is_linear=True)
    else:
        arr = codecs.decode_image(path)
        rgb = codecs.to_uint8_preview(arr)
    rgb = codecs.resize_max(np.ascontiguousarray(rgb), int(size))
    data = _encode_jpeg(rgb)
    with _lock:
        _cache[key] = data
        while len(_cache) > MAX_ENTRIES:
            _cache.popitem(last=False)
    return data
