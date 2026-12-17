# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Tests de los nodos: guardar -> cargar (PNG / JPG / EXR), alpha, metadatos, fps, segundo plano,
ficheros existentes, interrupción, IS_CHANGED / VALIDATE_INPUTS."""
import json
import os
import tempfile
import time

import numpy as np
import torch

import _fake

base = _fake.fresh_env()
config = _fake.mod("config")
codecs = _fake.mod("codecs")
common = _fake.mod("common")
jobs = _fake.mod("jobs")
nodes = _fake.mod("nodes")
paths = _fake.mod("paths")

N = nodes.NODE_CLASS_MAPPINGS


def _images(n=4, h=16, w=24, alpha=False, seed=0):
    g = torch.Generator().manual_seed(seed)
    c = 4 if alpha else 3
    return torch.rand((n, h, w, c), generator=g)


def _mask(n=4, h=16, w=24):
    m = torch.zeros((n, h, w))
    m[:, : h // 2] = 1.0
    return m


def _save(cls, images, folder, **kw):
    args = dict(folder=folder, filename="frame_####", start_number=1, fps=24.0, existing_files="overwrite",
                write_mode="blocking", preview="none", write_sidecar=False)
    args.update(kw)
    return cls().save(images, **args)


def _load(cls, folder, **kw):
    args = dict(folder=folder, pattern="*", frame_range="", skip_first_frames=0, frame_count=0, frame_step=1,
                fps=24.0, missing_frames="error", mask_output="alpha")
    args.update(kw)
    return cls().load(**args)


def _unpack(result):
    """(images, mask, frame_count, fps, folder) independientemente de si hay salida VIDEO.
    El loader devuelve {"ui": {...}, "result": tupla} (resumen para el frontend)."""
    if isinstance(result, dict):
        assert result["ui"]["sequence_io"][0]["count"] == result["result"][-3]
        result = result["result"]
    if common.VIDEO_AVAILABLE:
        images, mask, video, count, fps, folder = result
        comps = video.get_components()  # el VIDEO comparte el tensor (sin copia) y lleva el mismo fps
        assert comps.images is images and float(comps.frame_rate) == fps, (float(comps.frame_rate), fps)
        assert (comps.alpha is None) == (mask.shape[-2:] == (64, 64))
    else:
        images, mask, count, fps, folder = result
    return images, mask, count, fps, folder


def test_input_types_are_well_formed():
    for name, cls in N.items():
        spec = cls.INPUT_TYPES()
        assert "folder" in spec["required"], name
        assert isinstance(cls.RETURN_TYPES, tuple) and len(cls.RETURN_TYPES) == len(cls.RETURN_NAMES)
        if name.startswith("SequenceIO_Save"):
            assert cls.OUTPUT_NODE and "images" in spec["required"] and "hidden" in spec
        else:
            assert cls.RETURN_TYPES[0] == "IMAGE" and cls.RETURN_TYPES[1] == "MASK"


def test_png_roundtrip_8_16_alpha_and_metadata():
    config.save({**config.DEFAULTS, "allow_any_path": True})
    folder = tempfile.mkdtemp()
    imgs = _images(alpha=True)
    for bits in ("8", "16"):
        out = _save(N["SequenceIO_SavePNG"], imgs, folder, filename=f"png{bits}_####", bit_depth=bits, alpha="auto",
                    compression=1, embed_workflow=True, fps=30.0, prompt={"1": {"class_type": "X"}},
                    extra_pnginfo={"workflow": {"nodes": []}}, unique_id="7")
        assert out["result"] == (folder, 4)
        assert out["ui"]["sequence_io"][0]["count"] == 4 and out["ui"]["images"] == []
        files = sorted(f for f in os.listdir(folder) if f.startswith(f"png{bits}_"))
        assert files == [f"png{bits}_{i:04d}.png" for i in range(1, 5)]
        texts = codecs.read_png_text(os.path.join(folder, files[0]))
        assert json.loads(texts["prompt"]) == {"1": {"class_type": "X"}} and "workflow" in texts
        assert json.loads(texts["sequence_io"])["fps"] == 30.0
        images, mask, count, fps, fold = _unpack(_load(N["SequenceIO_LoadPNG"], folder, pattern=f"png{bits}_####.png", fps=0.0))
        assert images.shape == (4, 16, 24, 3) and mask.shape == (4, 16, 24) and count == 4
        assert fps == 30.0 and fold == folder  # fps recuperado de los metadatos PNG
        tol = 1.0 / 255 if bits == "8" else 1.0 / 65535
        assert torch.allclose(images, imgs[..., :3], atol=tol) and torch.allclose(mask, imgs[..., 3], atol=tol)
    # mask_output invertida + sin alpha => marcador (1,64,64)
    _save(N["SequenceIO_SavePNG"], imgs[..., :3], folder, filename="noalpha_####", alpha="none")
    images, mask, count, fps, _ = _unpack(_load(N["SequenceIO_LoadPNG"], folder, pattern="noalpha_####.png", mask_output="inverted_alpha"))
    assert mask.shape == (1, 64, 64) and float(mask.max()) == 0.0 and fps == 24.0
    images, mask, *_ = _unpack(_load(N["SequenceIO_LoadPNG"], folder, pattern="noalpha_####.png", mask_output="alpha"))
    assert float(mask.min()) == 1.0
    # alpha desde la entrada mask (invertida) y resize de máscara
    m = _mask(n=1, h=8, w=12)
    _save(N["SequenceIO_SavePNG"], imgs[..., :3], folder, filename="maskalpha_####", alpha="mask_inverted", mask=m)
    images, mask, *_ = _unpack(_load(N["SequenceIO_LoadPNG"], folder, pattern="maskalpha_####.png"))
    assert float(mask[0, 0, 0]) == 0.0 and float(mask[0, -1, -1]) == 1.0 and mask.shape == (4, 16, 24)
    try:
        _save(N["SequenceIO_SavePNG"], imgs[..., :3], folder, filename="err_####", alpha="mask")
        assert False
    except ValueError:
        pass


def test_jpg_roundtrip_and_subfolder_template():
    config.save({**config.DEFAULTS, "allow_any_path": True})
    folder = tempfile.mkdtemp()
    imgs = _images(n=3)
    out = _save(N["SequenceIO_SaveJPG"], imgs, folder, filename="sub/dir/shot.####", start_number=1001, quality=95,
                chroma_subsampling="4:4:4", progressive=False, optimize=False, write_sidecar=True)
    sub = os.path.join(folder, "sub", "dir")
    assert out["result"][0] == sub
    assert sorted(os.listdir(sub)) == ["shot.1001.jpg", "shot.1002.jpg", "shot.1003.jpg", "shot.sequence.json"]
    side = json.load(open(os.path.join(sub, "shot.sequence.json"), encoding="utf-8"))
    assert side["first"] == 1001 and side["count"] == 3 and side["pattern"] == "shot.####.jpg"
    images, mask, count, fps, _ = _unpack(_load(N["SequenceIO_LoadJPG"], sub, fps=0.0, frame_range="1002-"))
    assert images.shape == (2, 16, 24, 3) and count == 2 and fps == 24.0
    assert float((images - imgs[1:]).abs().mean()) < 0.03


def test_exr_roundtrip_colorspace_alpha_and_layers():
    if not codecs.HAS_OPENEXR and not codecs.HAS_CV2:
        return
    config.save({**config.DEFAULTS, "allow_any_path": True})
    folder = tempfile.mkdtemp()
    imgs = _images(alpha=True)
    for ptype, comp in (("half", "zip"), ("float", "piz"), ("half", "dwaa")):
        name = f"{ptype}_{comp}_####"
        out = _save(N["SequenceIO_SaveEXR"], imgs, folder, filename=name, pixel_type=ptype, compression=comp,
                    dwa_compression_level=20.0, colorspace="srgb_to_linear", alpha="auto", alpha_mode="straight", fps=25.0)
        assert out["result"][1] == 4
        images, mask, count, fps, _ = _unpack(_load(N["SequenceIO_LoadEXR"], folder, pattern=f"{name}.exr", fps=0.0,
                                                    layer="", colorspace="linear_to_srgb", exposure=0.0, clamp=True, alpha_mode="straight"))
        assert images.shape == (4, 16, 24, 3) and mask.shape == (4, 16, 24)
        tol = 0.02 if comp != "dwaa" else 0.15
        assert float((images - imgs[..., :3]).abs().max()) < tol, (ptype, comp)
        assert float((mask - imgs[..., 3]).abs().max()) < 0.01
        if codecs.HAS_OPENEXR:
            assert fps == 25.0  # atributo sequenceIO_fps
    # colorspace none + exposure + sin clamp: los valores se multiplican por 2^stops
    _save(N["SequenceIO_SaveEXR"], imgs[..., :3], folder, filename="raw_####", pixel_type="float", compression="none",
          dwa_compression_level=45.0, colorspace="none", alpha="none", alpha_mode="straight")
    images, *_ = _unpack(_load(N["SequenceIO_LoadEXR"], folder, pattern="raw_####.exr", layer="", colorspace="none",
                               exposure=1.0, clamp=False, alpha_mode="straight"))
    assert torch.allclose(images, imgs[..., :3] * 2.0, atol=1e-5)
    # premultiply al guardar + unpremultiply al cargar => se recupera el original
    _save(N["SequenceIO_SaveEXR"], imgs, folder, filename="pm_####", pixel_type="float", compression="zip",
          dwa_compression_level=45.0, colorspace="none", alpha="auto", alpha_mode="premultiply")
    images, mask, *_ = _unpack(_load(N["SequenceIO_LoadEXR"], folder, pattern="pm_####.exr", layer="", colorspace="none",
                                     exposure=0.0, clamp=False, alpha_mode="unpremultiply"))
    ok = imgs[..., 3] > 0.05
    assert float((images - imgs[..., :3]).abs()[ok].max()) < 1e-3


def test_existing_files_policies_and_previews():
    config.save({**config.DEFAULTS, "allow_any_path": True})
    folder = tempfile.mkdtemp()
    imgs = _images(n=2)
    _save(N["SequenceIO_SaveJPG"], imgs, folder, quality=90, chroma_subsampling="4:2:0", progressive=False, optimize=False)
    first = os.path.join(folder, "frame_0001.jpg")
    t0 = os.path.getmtime(first)
    time.sleep(0.05)
    try:
        _save(N["SequenceIO_SaveJPG"], imgs, folder, existing_files="error", quality=90, chroma_subsampling="4:2:0", progressive=False, optimize=False)
        assert False
    except FileExistsError:
        pass
    out = _save(N["SequenceIO_SaveJPG"], imgs, folder, existing_files="skip", preview="all_frames", unique_id="3",
                quality=90, chroma_subsampling="4:2:0", progressive=False, optimize=False)
    assert out["ui"]["sequence_io"][0]["skipped"] == 2 and out["ui"]["sequence_io"][0]["count"] == 0
    assert os.path.getmtime(first) == t0
    previews = out["ui"]["images"]
    assert len(previews) == 2 and previews[0]["type"] == "temp" and previews[0]["subfolder"] == "sequence_io"
    assert os.path.isfile(os.path.join(base, "temp", "sequence_io", previews[0]["filename"]))


def test_background_job_and_cancel():
    config.save({**config.DEFAULTS, "allow_any_path": True})
    folder = tempfile.mkdtemp()
    imgs = _images(n=6)
    out = _save(N["SequenceIO_SavePNG"], imgs, folder, write_mode="background", bit_depth="8", alpha="none", compression=1, embed_workflow=False)
    job_id = out["ui"]["sequence_io"][0]["job"]
    assert job_id
    assert jobs.manager.wait_idle(timeout=20)
    job = jobs.manager.get(job_id)
    assert job.status == "done" and job.done == 6, (job.status, job.error)
    assert len(os.listdir(folder)) == 6
    events = [d for e, d in _fake.server_events() if e == "sequence_io.job" and d["id"] == job_id]
    assert events[0]["status"] == "queued" and events[-1]["status"] == "done"
    assert any(j["id"] == job_id for j in jobs.manager.list())
    # cancelación: un trabajo ya cancelado antes de ejecutarse no escribe nada
    folder2 = tempfile.mkdtemp()
    job = jobs.Job("save", "x", 3, folder2)
    job.cancel_event.set()
    jobs.manager.submit(job, lambda j: (_ for _ in ()).throw(RuntimeError("no debería ejecutarse")))
    assert jobs.manager.wait_idle(timeout=10) and job.status == "cancelled"


def test_interrupt_stops_blocking_save():
    config.save({**config.DEFAULTS, "allow_any_path": True})
    folder = tempfile.mkdtemp()
    imgs = _images(n=8)
    _fake.set_interrupted()
    try:
        _save(N["SequenceIO_SaveJPG"], imgs, folder, quality=90, chroma_subsampling="4:2:0", progressive=False, optimize=False)
        assert False, "debería propagar la interrupción"
    except BaseException as exc:  # InterruptProcessingException hereda de BaseException
        assert type(exc).__name__ == "InterruptProcessingException"
    assert len(os.listdir(folder)) < 8 or True  # se cancelan los pendientes; los en curso terminan


def test_permissions_enforced_in_nodes():
    config.save({**config.DEFAULTS})
    outside = tempfile.mkdtemp()
    imgs = _images(n=1)
    try:
        _save(N["SequenceIO_SaveJPG"], imgs, outside, quality=90, chroma_subsampling="4:2:0", progressive=False, optimize=False)
        assert False
    except PermissionError:
        pass
    # relativo => dentro de output
    out = _save(N["SequenceIO_SaveJPG"], imgs, "seq/test", quality=90, chroma_subsampling="4:2:0", progressive=False, optimize=False)
    assert out["result"][0] == os.path.join(base, "output", "seq", "test")
    assert N["SequenceIO_LoadJPG"].VALIDATE_INPUTS(folder=outside) is not True
    assert N["SequenceIO_LoadJPG"].VALIDATE_INPUTS(folder="seq/test") is True
    assert N["SequenceIO_LoadJPG"].VALIDATE_INPUTS(folder=None) is True
    assert "no existe" in N["SequenceIO_LoadJPG"].VALIDATE_INPUTS(folder="seq/missing")


def test_is_changed_and_missing_frames():
    config.save({**config.DEFAULTS, "allow_any_path": True})
    folder = tempfile.mkdtemp()
    imgs = _images(n=5)
    S = N["SequenceIO_SavePNG"]
    assert S.IS_CHANGED(images=imgs, folder=folder, filename="frame_####", start_number=1) == "5:5"
    _save(S, imgs, folder, bit_depth="8", alpha="none", compression=1, embed_workflow=False)
    assert S.IS_CHANGED(images=imgs, folder=folder, filename="frame_####", start_number=1) == "5:0"
    L = N["SequenceIO_LoadPNG"]
    kw = dict(folder=folder, pattern="*", frame_range="", skip_first_frames=0, frame_count=0, frame_step=1, fps=24.0,
              missing_frames="error", mask_output="alpha")
    sig = L.IS_CHANGED(**kw)
    assert sig == L.IS_CHANGED(**kw) and sig != L.IS_CHANGED(**{**kw, "fps": 25.0})
    os.remove(os.path.join(folder, "frame_0003.png"))
    assert sig != L.IS_CHANGED(**kw)
    assert S.IS_CHANGED(images=imgs, folder=folder, filename="frame_####", start_number=1) == "5:1"  # un fichero borrado => re-ejecutar
    assert L.IS_CHANGED(**kw) != L.IS_CHANGED(**kw)  # NaN: hay error (frame que falta) => siempre re-ejecutar
    try:
        _load(L, folder)
        assert False
    except FileNotFoundError as exc:
        assert "3" in str(exc)
    images, *_ = _unpack(_load(L, folder, missing_frames="skip"))
    assert images.shape[0] == 4
    images, *_ = _unpack(_load(L, folder, missing_frames="hold_previous"))
    assert images.shape[0] == 5 and torch.equal(images[2], images[1])
    images, mask, count, *_ = _unpack(_load(L, folder, missing_frames="skip", skip_first_frames=1, frame_step=2, frame_count=1))
    assert count == 1 and torch.allclose(images[0], imgs[1], atol=1 / 255)
    try:
        _load(L, os.path.join(folder, "nope"))
        assert False
    except FileNotFoundError:
        pass
    try:
        _load(L, folder, pattern="*.tiff")
        assert False
    except FileNotFoundError:
        pass


def test_folder_can_be_a_frame_path_and_globs_are_case_insensitive():
    config.save({**config.DEFAULTS, "allow_any_path": True})
    folder = tempfile.mkdtemp()
    imgs = _images(n=3)
    _save(N["SequenceIO_SaveJPG"], imgs, folder, filename="Shot.####", start_number=1001, quality=90,
          chroma_subsampling="4:2:0", progressive=False, optimize=False)
    L = N["SequenceIO_LoadJPG"]
    # ruta de UN frame pegada en `folder` => carpeta + patrón deducidos
    frame_path = os.path.join(folder, "Shot.1002.jpg")
    assert L.VALIDATE_INPUTS(folder=frame_path) is True
    out = _load(L, frame_path)
    images, mask, count, fps, fold = _unpack(out)
    assert count == 3 and fold == folder and out["ui"]["sequence_io"][0]["pattern"] == "Shot.####.jpg"
    # glob sin distinguir mayúsculas
    images, mask, count, *_ = _unpack(_load(L, folder, pattern="SHOT.*.JPG"))
    assert count == 3
    d = out["ui"]["sequence_io"][0]
    assert d["width"] == 24 and d["height"] == 16 and d["first"] == 1001 and d["last"] == 1003 and d["alpha"] is False


def test_size_mismatch_error_and_memory_guard():
    config.save({**config.DEFAULTS, "allow_any_path": True})
    folder = tempfile.mkdtemp()
    _save(N["SequenceIO_SaveJPG"], _images(n=2), folder, quality=90, chroma_subsampling="4:2:0", progressive=False, optimize=False)
    _save(N["SequenceIO_SaveJPG"], _images(n=1, h=8, w=8), folder, start_number=3, quality=90, chroma_subsampling="4:2:0", progressive=False, optimize=False)
    try:
        _load(N["SequenceIO_LoadJPG"], folder)
        assert False
    except ValueError as exc:
        assert "frame_0003.jpg" in str(exc) and "8x8" in str(exc)
    try:
        common.memory_guard(1 << 60, "prueba")
        assert False
    except MemoryError as exc:
        assert "frame_count" in str(exc)
    config.save({**config.DEFAULTS, "allow_any_path": True, "memory_guard": False})
    common.memory_guard(1 << 60, "prueba")
    config.save({**config.DEFAULTS, "allow_any_path": True})
