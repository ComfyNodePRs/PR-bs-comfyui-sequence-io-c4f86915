# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Tests de los códecs: PNG 8/16 (+alpha, metadatos), JPG, EXR half/float/compresiones, miniaturas."""
import os
import tempfile

import numpy as np
from PIL import Image

import _fake

_fake.fresh_env()
codecs = _fake.mod("codecs")
thumbs = _fake.mod("thumbs")


def _rgba(h=24, w=32, dtype=np.uint8):
    rng = np.random.default_rng(0)
    if dtype == np.uint8:
        return rng.integers(0, 256, (h, w, 4), dtype=np.uint8)
    return rng.integers(0, 65536, (h, w, 4), dtype=np.uint16)


def test_png_roundtrip_8_and_16_with_alpha_and_text():
    d = tempfile.mkdtemp()
    for dtype in (np.uint8, np.uint16):
        arr = _rgba(dtype=dtype)
        p = os.path.join(d, f"t_{np.dtype(dtype).name}.png")
        codecs.write_bytes_atomic(p, codecs.encode_png(arr, 3, {"fps": "25", "workflow": '{"a": "ñ"}', "sequence_io": "{}"}))
        back = codecs.decode_image(p)
        assert back.dtype == dtype and back.shape == arr.shape
        assert np.array_equal(back, arr)
        texts = codecs.read_png_text(p)
        assert texts["fps"] == "25" and texts["workflow"] == '{"a": "ñ"}'
        # PIL también ve los chunks de texto (compatibilidad con el cargador de workflows de ComfyUI)
        with Image.open(p) as im:
            assert im.text.get("fps") == "25"
    # RGB sin alpha y gris
    rgb = _rgba()[:, :, :3]
    p = os.path.join(d, "rgb.png")
    codecs.write_bytes_atomic(p, codecs.encode_png(np.ascontiguousarray(rgb), 1))
    assert np.array_equal(codecs.decode_image(p), rgb)
    assert not os.path.exists(p + ".tmp")


def test_jpg_roundtrip_close():
    d = tempfile.mkdtemp()
    rgb = np.ascontiguousarray(_rgba(64, 64)[:, :, :3])
    rgb[:] = 128
    rgb[:, :32, 0] = 200
    p = os.path.join(d, "t.jpg")
    codecs.write_bytes_atomic(p, codecs.encode_jpg(rgb, 95, "4:4:4"))
    back = codecs.decode_image(p)
    assert back.dtype == np.uint8 and back.shape == rgb.shape
    assert np.abs(back.astype(int) - rgb.astype(int)).mean() < 3
    for ss in ("4:2:2", "4:2:0"):
        codecs.write_bytes_atomic(p, codecs.encode_jpg(rgb, 80, ss, progressive=True, optimize=True))
        assert codecs.decode_image(p).shape == rgb.shape


def test_exr_roundtrip_types_and_compressions():
    if not codecs.HAS_OPENEXR:
        print("  (OpenEXR no disponible: test EXR omitido)")
        return
    d = tempfile.mkdtemp()
    rng = np.random.default_rng(1)
    rgb = (rng.random((20, 30, 3), dtype=np.float32) * 8.0)
    alpha = rng.random((20, 30), dtype=np.float32)
    for comp in codecs.EXR_COMPRESSIONS:
        for ptype in ("half", "float"):
            p = os.path.join(d, f"t_{comp}_{ptype}.exr")
            codecs.write_exr(p, rgb, alpha, ptype, comp, 45.0, {"sequenceIO_fps": 25.0, "sequenceIO_frame": 3})
            back, hdr = codecs.decode_exr(p)
            assert back.shape == (20, 30, 4), (comp, ptype, back.shape)
            expected_dtype = np.float16 if ptype == "half" else np.float32
            assert back.dtype == expected_dtype, (comp, ptype, back.dtype)
            tol = {"none": 0, "rle": 0, "zips": 0, "zip": 0, "piz": 0}.get(comp, None)
            err = float(np.abs(back[:, :, :3].astype(np.float32) - rgb).max())
            if tol == 0 and ptype == "float":
                assert err == 0.0, (comp, ptype, err)
            elif tol == 0:
                assert err < 0.01, (comp, ptype, err)  # cuantización half
            else:
                assert err < 1.0, (comp, ptype, err)   # lossy
            assert hdr["attrs"]["sequenceIO_fps"] == 25.0 and hdr["attrs"]["sequenceIO_frame"] == 3
    h = codecs.read_exr_header(p)
    assert h["width"] == 30 and h["height"] == 20 and "A" in h["channels"]
    assert codecs.image_size(p) == (30, 20)
    # sin alpha
    p = os.path.join(d, "rgb.exr")
    codecs.write_exr(p, rgb, None, "half", "zip")
    assert codecs.decode_exr(p)[0].shape == (20, 30, 3)


def test_exr_layers_and_display_window():
    if not codecs.HAS_OPENEXR:
        return
    import OpenEXR
    d = tempfile.mkdtemp()
    h, w = 8, 10
    base = np.ones((h, w, 3), dtype=np.float32)
    diff = np.full((h, w, 3), 0.25, dtype=np.float32)
    z = np.arange(h * w, dtype=np.float32).reshape(h, w)
    p = os.path.join(d, "layers.exr")
    OpenEXR.File({}, {"R": base[..., 0], "G": base[..., 1], "B": base[..., 2], "diffuse.R": diff[..., 0],
                      "diffuse.G": diff[..., 1], "diffuse.B": diff[..., 2], "Z": z}).write(p)
    assert np.allclose(codecs.decode_exr(p, "")[0], 1.0)
    assert np.allclose(codecs.decode_exr(p, "diffuse")[0], 0.25)
    zz, _ = codecs.decode_exr(p, "Z")
    assert zz.shape == (h, w, 1) and float(zz[-1, -1, 0]) == h * w - 1
    try:
        codecs.decode_exr(p, "nope")
        assert False
    except ValueError as exc:
        assert "diffuse" in str(exc)
    # dataWindow menor que displayWindow: se rellena a displayWindow
    p2 = os.path.join(d, "crop.exr")
    OpenEXR.File({"dataWindow": ((2, 1), (2 + w - 1, 1 + h - 1)), "displayWindow": ((0, 0), (19, 11))},
                 {"RGB": diff}).write(p2)
    arr, _ = codecs.decode_exr(p2)
    assert arr.shape == (12, 20, 3) and float(arr[0, 0, 0]) == 0.0 and float(arr[1, 2, 0]) == 0.25
    assert codecs.image_size(p2) == (20, 12)


def test_thumbnail_all_formats():
    d = tempfile.mkdtemp()
    arr = _rgba(40, 60)
    p = os.path.join(d, "a.png")
    codecs.write_bytes_atomic(p, codecs.encode_png(arr))
    data = thumbs.thumbnail(p, 32)
    assert data[:2] == b"\xff\xd8"  # JPEG
    assert thumbs.thumbnail(p, 32) is data  # caché
    with Image.open(p.replace("a.png", "a.png")) as im:
        assert im.size == (60, 40)
    if codecs.HAS_OPENEXR:
        pe = os.path.join(d, "a.exr")
        codecs.write_exr(pe, np.ones((40, 60, 3), np.float32) * 5, None, "half", "zip")
        assert thumbs.thumbnail(pe, 32)[:2] == b"\xff\xd8"
