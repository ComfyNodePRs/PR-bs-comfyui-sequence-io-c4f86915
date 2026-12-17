# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Códecs de imagen: PNG / JPG (OpenCV, con PIL de respaldo) y EXR (OpenEXR 3.x, con OpenCV de respaldo).

Convenciones:
  - Las funciones `decode_*` devuelven un numpy RGB(A) contiguo, en orden RGB y en su dtype nativo
    (uint8, uint16, float16/float32). Canales: 1 (gris), 3 (RGB) o 4 (RGBA). El llamador escala.
  - Las funciones `encode_*` reciben numpy RGB(A) ya convertido al dtype de destino y devuelven bytes.
  - Toda la E/S de ficheros usa `np.fromfile` / `write_bytes_atomic` (rutas Unicode en Windows,
    escritura atómica `.tmp` + `os.replace` para que un watcher nunca vea un frame a medias).

Todo el trabajo pesado (codificar, decodificar, convertir) libera el GIL en OpenCV / OpenEXR /
torch, por eso el loader/saver lo reparten en un pool de hilos.
"""
import logging
import os
import struct
import zlib

import numpy as np

log = logging.getLogger("SequenceIO")

try:
    import cv2
    HAS_CV2 = True
except Exception:  # pragma: no cover
    cv2 = None
    HAS_CV2 = False

try:
    import OpenEXR
    HAS_OPENEXR = hasattr(OpenEXR, "File")  # API nueva (>= 3.2)
except Exception:  # pragma: no cover
    OpenEXR = None
    HAS_OPENEXR = False

from PIL import Image

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

EXR_COMPRESSIONS = ["none", "rle", "zips", "zip", "piz", "pxr24", "b44", "b44a", "dwaa", "dwab"]
if HAS_OPENEXR and hasattr(OpenEXR, "HTJ2K32_COMPRESSION"):
    EXR_COMPRESSIONS += ["htj2k32", "htj2k256"]

_backend_warned = set()


def _warn_once(key, msg):
    if key not in _backend_warned:
        _backend_warned.add(key)
        log.warning("[SequenceIO] %s", msg)


# ----------------------------------------------------------------------------------------------
# Ficheros
# ----------------------------------------------------------------------------------------------

def read_bytes(path):
    return np.fromfile(path, dtype=np.uint8)


def write_bytes_atomic(path, data):
    """Escribe `data` en `path` de forma atómica (tmp + os.replace)."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


# ----------------------------------------------------------------------------------------------
# PNG metadata (tEXt / iTXt) sin depender de PIL: se insertan chunks tras IHDR en bytes ya codificados
# ----------------------------------------------------------------------------------------------

def _png_chunk(ctype, data):
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)


def png_inject_text(png_bytes, texts):
    """Inserta `texts` ({clave: str}) como chunks tEXt (latin-1) o iTXt (UTF-8) tras IHDR."""
    if not texts:
        return png_bytes
    if isinstance(png_bytes, np.ndarray):
        png_bytes = png_bytes.tobytes()
    if png_bytes[:8] != PNG_SIGNATURE:
        raise ValueError("No es un PNG válido")
    ihdr_len = struct.unpack(">I", png_bytes[8:12])[0]
    cut = 8 + 4 + 4 + ihdr_len + 4
    chunks = []
    for key, value in texts.items():
        key_b = str(key).encode("latin-1", "replace")[:79]
        value = "" if value is None else str(value)
        try:
            chunks.append(_png_chunk(b"tEXt", key_b + b"\x00" + value.encode("latin-1")))
        except UnicodeEncodeError:
            chunks.append(_png_chunk(b"iTXt", key_b + b"\x00\x00\x00" + b"\x00" + b"\x00" + value.encode("utf-8")))
    return png_bytes[:cut] + b"".join(chunks) + png_bytes[cut:]


def read_png_text(path, max_bytes=4 * 1024 * 1024):
    """Lee los chunks de texto de un PNG (se detiene en IDAT). Devuelve {clave: str}."""
    out = {}
    with open(path, "rb") as fh:
        if fh.read(8) != PNG_SIGNATURE:
            return out
        read = 8
        while read < max_bytes:
            head = fh.read(8)
            if len(head) < 8:
                break
            length, ctype = struct.unpack(">I4s", head)
            if ctype in (b"IDAT", b"IEND"):
                break
            data = fh.read(length)
            fh.read(4)  # crc
            read += 12 + length
            try:
                if ctype == b"tEXt":
                    k, _, v = data.partition(b"\x00")
                    out[k.decode("latin-1")] = v.decode("latin-1")
                elif ctype == b"iTXt":
                    k, _, rest = data.partition(b"\x00")
                    comp_flag = rest[0]
                    rest = rest[2:]
                    _lang, _, rest = rest.partition(b"\x00")
                    _trans, _, text = rest.partition(b"\x00")
                    if comp_flag:
                        text = zlib.decompress(text)
                    out[k.decode("latin-1")] = text.decode("utf-8", "replace")
                elif ctype == b"zTXt":
                    k, _, rest = data.partition(b"\x00")
                    out[k.decode("latin-1")] = zlib.decompress(rest[1:]).decode("latin-1")
            except Exception:  # noqa: BLE001
                continue
    return out


# ----------------------------------------------------------------------------------------------
# PNG / JPG
# ----------------------------------------------------------------------------------------------

def _to_rgb_order(arr):
    """BGR(A) de OpenCV -> RGB(A)."""
    if arr.ndim == 2:
        return arr
    c = arr.shape[2]
    if c == 3:
        return cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)
    if c == 4:
        return cv2.cvtColor(arr, cv2.COLOR_BGRA2RGBA)
    return arr


def _to_bgr_order(arr):
    c = arr.shape[2]
    if c == 3:
        return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    if c == 4:
        return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGRA)
    return arr


def decode_image(path):
    """PNG / JPG -> numpy RGB(A) nativo (uint8/uint16), (H,W,C) con C en {1,3,4}."""
    if HAS_CV2:
        buf = read_bytes(path)
        arr = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED | cv2.IMREAD_IGNORE_ORIENTATION)
        if arr is None:
            raise ValueError(f"OpenCV no pudo decodificar: {path}")
        if arr.ndim == 2:
            arr = arr[:, :, None]
        elif arr.shape[2] == 2:  # gris + alpha
            arr = np.concatenate([np.repeat(arr[:, :, :1], 3, axis=2), arr[:, :, 1:2]], axis=2)
        else:
            arr = _to_rgb_order(arr)
        if arr.dtype not in (np.uint8, np.uint16):
            arr = np.clip(arr, 0, 255).astype(np.uint8) if arr.dtype.kind == "f" else arr.astype(np.uint16)
        return np.ascontiguousarray(arr)
    # Respaldo PIL (8 bits; los PNG de 16 bits RGB se degradan a 8)
    _warn_once("pil-decode", "OpenCV no está instalado: usando PIL (los PNG de 16 bits se leen a 8 bits).")
    with Image.open(path) as im:
        im.load()
        has_alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
        if im.mode == "I;16" or im.mode == "I":
            arr = np.asarray(im, dtype=np.uint16 if im.mode == "I;16" else np.int32)
            if arr.dtype != np.uint16:
                arr = np.clip(arr, 0, 65535).astype(np.uint16)
            return np.ascontiguousarray(arr[:, :, None])
        im = im.convert("RGBA" if has_alpha else "RGB")
        return np.ascontiguousarray(np.asarray(im))


def encode_png(arr, compression=4, texts=None):
    """arr: RGB(A) uint8/uint16 -> bytes PNG (con chunks de texto opcionales)."""
    if HAS_CV2:
        ok, buf = cv2.imencode(".png", _to_bgr_order(arr), [cv2.IMWRITE_PNG_COMPRESSION, int(compression)])
        if not ok:
            raise RuntimeError("OpenCV no pudo codificar el PNG")
        data = buf.tobytes()
    else:
        if arr.dtype != np.uint8:
            raise RuntimeError("Guardar PNG de 16 bits requiere OpenCV: pip install opencv-python")
        import io
        bio = io.BytesIO()
        Image.fromarray(arr).save(bio, format="PNG", compress_level=int(compression))
        data = bio.getvalue()
    return png_inject_text(data, texts) if texts else data


def encode_jpg(arr, quality=95, subsampling="4:4:4", progressive=False, optimize=False):
    """arr: RGB uint8 -> bytes JPEG."""
    if HAS_CV2:
        params = [cv2.IMWRITE_JPEG_QUALITY, int(quality)]
        factor = {"4:4:4": "IMWRITE_JPEG_SAMPLING_FACTOR_444", "4:2:2": "IMWRITE_JPEG_SAMPLING_FACTOR_422",
                  "4:2:0": "IMWRITE_JPEG_SAMPLING_FACTOR_420"}.get(subsampling)
        if factor and hasattr(cv2, "IMWRITE_JPEG_SAMPLING_FACTOR") and hasattr(cv2, factor):
            params += [cv2.IMWRITE_JPEG_SAMPLING_FACTOR, getattr(cv2, factor)]
        if progressive:
            params += [cv2.IMWRITE_JPEG_PROGRESSIVE, 1]
        if optimize:
            params += [cv2.IMWRITE_JPEG_OPTIMIZE, 1]
        ok, buf = cv2.imencode(".jpg", _to_bgr_order(arr), params)
        if not ok:
            raise RuntimeError("OpenCV no pudo codificar el JPEG")
        return buf.tobytes()
    import io
    bio = io.BytesIO()
    ss = {"4:4:4": 0, "4:2:2": 1, "4:2:0": 2}.get(subsampling, 0)
    Image.fromarray(arr).save(bio, format="JPEG", quality=int(quality), subsampling=ss,
                              progressive=bool(progressive), optimize=bool(optimize))
    return bio.getvalue()


def image_size(path):
    """(ancho, alto) leyendo solo la cabecera (PNG/JPG vía PIL, EXR vía OpenEXR)."""
    if path.lower().endswith(".exr"):
        hdr = read_exr_header(path)
        return hdr.get("width"), hdr.get("height")
    with Image.open(path) as im:
        return im.size


# ----------------------------------------------------------------------------------------------
# EXR
# ----------------------------------------------------------------------------------------------

def _exr_compression_const(name):
    name = str(name).lower()
    table = {
        "none": "NO_COMPRESSION", "rle": "RLE_COMPRESSION", "zips": "ZIPS_COMPRESSION", "zip": "ZIP_COMPRESSION",
        "piz": "PIZ_COMPRESSION", "pxr24": "PXR24_COMPRESSION", "b44": "B44_COMPRESSION", "b44a": "B44A_COMPRESSION",
        "dwaa": "DWAA_COMPRESSION", "dwab": "DWAB_COMPRESSION", "htj2k32": "HTJ2K32_COMPRESSION",
        "htj2k256": "HTJ2K256_COMPRESSION",
    }
    attr = table.get(name)
    if attr is None or not hasattr(OpenEXR, attr):
        raise ValueError(f"Compresión EXR no soportada por esta versión de OpenEXR: {name}")
    return getattr(OpenEXR, attr)


def _window(h, key):
    win = h.get(key)
    if win is None:
        return None
    (x0, y0), (x1, y1) = (tuple(int(v) for v in win[0]), tuple(int(v) for v in win[1]))
    return x0, y0, x1, y1


def read_exr_header(path):
    """Cabecera de un EXR: width/height (displayWindow), canales, atributos personalizados."""
    if not HAS_OPENEXR:
        return {}
    f = OpenEXR.File(path, header_only=True)
    h = f.header()
    disp = _window(h, "displayWindow")
    data = _window(h, "dataWindow") or disp
    out = {"attrs": {}}
    if disp:
        out["width"] = disp[2] - disp[0] + 1
        out["height"] = disp[3] - disp[1] + 1
    if data:
        out["data_window"] = data
    out["channels"] = [getattr(c, "name", str(c)) for c in h.get("channels", [])] if isinstance(h.get("channels"), list) else []
    for k, v in h.items():
        if isinstance(v, (int, float, str)):
            out["attrs"][k] = v
    return out


def _fit_display_window(arr, h):
    """Si dataWindow != displayWindow, encaja el array en el displayWindow (relleno con ceros)."""
    disp = _window(h, "displayWindow")
    data = _window(h, "dataWindow")
    if not disp or not data or disp == data:
        return arr
    dw = disp[2] - disp[0] + 1
    dh = disp[3] - disp[1] + 1
    out = np.zeros((dh, dw) + arr.shape[2:], dtype=arr.dtype)
    # Intersección data ∩ display, en coordenadas de cada uno
    x0 = max(data[0], disp[0]); y0 = max(data[1], disp[1])
    x1 = min(data[2], disp[2]); y1 = min(data[3], disp[3])
    if x1 >= x0 and y1 >= y0:
        out[y0 - disp[1]: y1 - disp[1] + 1, x0 - disp[0]: x1 - disp[0] + 1] = \
            arr[y0 - data[1]: y1 - data[1] + 1, x0 - data[0]: x1 - data[0] + 1]
    return out


def exr_layers(channels):
    """Nombres de capa disponibles a partir del dict de canales agrupados de OpenEXR."""
    names = []
    for k in channels:
        if k in ("RGB", "RGBA", "R", "G", "B", "A"):
            if "" not in names:
                names.insert(0, "")
        else:
            base = k.rsplit(".", 1)[0] if "." in k else k
            if base not in names:
                names.append(base)
    return names


def decode_exr(path, layer=""):
    """EXR -> (numpy float16/float32/uint32 (H,W,C) con C en {1,3,4}, header dict)."""
    layer = (layer or "").strip()
    if HAS_OPENEXR:
        f = OpenEXR.File(path)  # separate_channels=False agrupa R,G,B,A en "RGB"/"RGBA"
        h = f.header()
        chans = f.channels()
        arr = None
        if not layer:
            for key in ("RGBA", "RGB"):
                if key in chans:
                    arr = chans[key].pixels
                    break
            if arr is None and all(k in chans for k in ("R", "G", "B")):
                parts = [chans[k].pixels for k in ("R", "G", "B")] + ([chans["A"].pixels] if "A" in chans else [])
                arr = np.stack(parts, axis=-1)
            if arr is None:
                for key in ("Y", "Z"):
                    if key in chans:
                        arr = chans[key].pixels
                        break
        else:
            for key in (layer, f"{layer}.RGBA", f"{layer}.RGB"):
                if key in chans:
                    arr = chans[key].pixels
                    break
            if arr is None:
                rgb = [chans.get(f"{layer}.{c}") for c in ("R", "G", "B")]
                if all(c is not None for c in rgb):
                    parts = [c.pixels for c in rgb]
                    if f"{layer}.A" in chans:
                        parts.append(chans[f"{layer}.A"].pixels)
                    arr = np.stack(parts, axis=-1)
        if arr is None:
            avail = ", ".join(repr(l) for l in exr_layers(chans)) or "(ninguna)"
            raise ValueError(f"El EXR no tiene la capa '{layer or 'RGB'}'. Capas disponibles: {avail} — {path}")
        if arr.ndim == 2:
            arr = arr[:, :, None]
        elif arr.ndim == 3 and arr.shape[2] == 2:
            arr = arr[:, :, :1]
        arr = _fit_display_window(arr, h)
        header = {"attrs": {k: v for k, v in h.items() if isinstance(v, (int, float, str))}}
        return np.ascontiguousarray(arr), header
    if HAS_CV2:
        _warn_once("cv2-exr", "OpenEXR no está instalado: leyendo EXR con OpenCV (solo RGB(A) base, sin capas). "
                              "Recomendado: pip install OpenEXR")
        arr = cv2.imdecode(read_bytes(path), cv2.IMREAD_UNCHANGED)
        if arr is None:
            raise ValueError(f"OpenCV no pudo leer el EXR: {path}. Instala: pip install OpenEXR")
        if arr.ndim == 2:
            arr = arr[:, :, None]
        else:
            arr = _to_rgb_order(arr)
        return np.ascontiguousarray(arr.astype(np.float32, copy=False)), {"attrs": {}}
    raise RuntimeError("Para leer EXR instala OpenEXR: pip install OpenEXR")


def write_exr(path, rgb, alpha=None, pixel_type="half", compression="zip", dwa_level=45.0, attrs=None):
    """Escribe un EXR scanline. rgb: numpy float32 (H,W,3); alpha: (H,W) float32 o None."""
    dtype = np.float16 if str(pixel_type).lower().startswith("half") else np.float32
    if alpha is not None:
        pixels = np.concatenate([rgb, alpha[:, :, None]], axis=2)
        key = "RGBA"
    else:
        pixels = rgb
        key = "RGB"
    pixels = np.ascontiguousarray(pixels.astype(dtype, copy=False))
    tmp = f"{path}.{os.getpid()}.tmp.exr"
    try:
        if HAS_OPENEXR:
            header = {"compression": _exr_compression_const(compression), "type": OpenEXR.scanlineimage}
            if str(compression).lower() in ("dwaa", "dwab"):
                header["dwaCompressionLevel"] = float(dwa_level)
            for k, v in (attrs or {}).items():
                if isinstance(v, (int, float, str)):
                    header[k] = v
            OpenEXR.File(header, {key: pixels}).write(tmp)
        elif HAS_CV2:
            _warn_once("cv2-exr-w", "OpenEXR no está instalado: escribiendo EXR con OpenCV (sin atributos). "
                                    "Recomendado: pip install OpenEXR")
            params = []
            if hasattr(cv2, "IMWRITE_EXR_TYPE"):
                params += [cv2.IMWRITE_EXR_TYPE, cv2.IMWRITE_EXR_TYPE_HALF if dtype == np.float16 else cv2.IMWRITE_EXR_TYPE_FLOAT]
            comp_attr = f"IMWRITE_EXR_COMPRESSION_{str(compression).upper()}"
            if hasattr(cv2, "IMWRITE_EXR_COMPRESSION") and hasattr(cv2, comp_attr):
                params += [cv2.IMWRITE_EXR_COMPRESSION, getattr(cv2, comp_attr)]
            if hasattr(cv2, "IMWRITE_EXR_COMPRESSION") and str(compression).lower() in ("dwaa", "dwab") and hasattr(cv2, "IMWRITE_EXR_DWA_COMPRESSION_LEVEL"):
                params += [cv2.IMWRITE_EXR_DWA_COMPRESSION_LEVEL, int(dwa_level)]
            ok, buf = cv2.imencode(".exr", _to_bgr_order(pixels.astype(np.float32)), params)
            if not ok:
                raise RuntimeError("OpenCV no pudo codificar el EXR. Instala: pip install OpenEXR")
            with open(tmp, "wb") as fh:
                fh.write(buf.tobytes())
        else:
            raise RuntimeError("Para escribir EXR instala OpenEXR: pip install OpenEXR")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


# ----------------------------------------------------------------------------------------------
# Utilidades comunes
# ----------------------------------------------------------------------------------------------

def to_uint8_preview(arr, is_linear=False):
    """Cualquier decodificado -> uint8 RGB (para miniaturas / previews)."""
    if arr.ndim == 3 and arr.shape[2] == 1:
        arr = np.repeat(arr, 3, axis=2)
    rgb = arr[:, :, :3]
    if rgb.dtype == np.uint8:
        return np.ascontiguousarray(rgb)
    if rgb.dtype == np.uint16:
        return np.ascontiguousarray((rgb >> 8).astype(np.uint8))
    x = rgb.astype(np.float32)
    if is_linear:
        x = np.clip(x, 0, None)
        x = np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(np.maximum(x, 1e-12), 1 / 2.4) - 0.055)
    return np.ascontiguousarray((np.clip(x, 0, 1) * 255 + 0.5).astype(np.uint8))


def resize_max(arr_u8, max_side):
    h, w = arr_u8.shape[:2]
    scale = max_side / float(max(h, w))
    if scale >= 1.0:
        return arr_u8
    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
    if HAS_CV2:
        return cv2.resize(arr_u8, (nw, nh), interpolation=cv2.INTER_AREA)
    return np.asarray(Image.fromarray(arr_u8).resize((nw, nh), Image.LANCZOS))


def backend_info():
    return {
        "opencv": HAS_CV2, "opencv_version": getattr(cv2, "__version__", None) if HAS_CV2 else None,
        "openexr": HAS_OPENEXR, "openexr_version": getattr(OpenEXR, "__version__", None) if HAS_OPENEXR else None,
        "exr_compressions": EXR_COMPRESSIONS,
    }
