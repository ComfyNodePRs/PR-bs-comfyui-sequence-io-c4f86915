# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Tests del modelo de permisos y la resolución de carpetas."""
import os
import tempfile

import _fake

base = _fake.fresh_env()
config = _fake.mod("config")
paths = _fake.mod("paths")


def _reset(**kw):
    config.save({**config.DEFAULTS, **kw})


def test_default_restricted_to_comfy_dirs():
    _reset()
    d = paths.comfy_dirs()
    assert paths.is_allowed(d["output"], "write")
    assert paths.is_allowed(os.path.join(d["output"], "sub", "deeper"), "write")
    assert paths.is_allowed(d["input"], "read")
    assert not paths.is_allowed(d["input"], "write")
    outside = tempfile.mkdtemp()
    assert not paths.is_allowed(outside, "read")
    try:
        paths.check_allowed(outside, "write")
        assert False
    except PermissionError as exc:
        assert "allowed_roots" in str(exc)
    # `..` no permite escapar
    assert not paths.is_allowed(os.path.join(d["output"], "..", "escape"), "write")


def test_allow_any_path_and_allowed_roots():
    outside = tempfile.mkdtemp()
    _reset(allow_any_path=True)
    assert paths.is_allowed(outside, "write")
    assert paths.allowed_roots("write") is None
    _reset(allow_any_path=False, allowed_roots=[outside])
    assert paths.is_allowed(os.path.join(outside, "x"), "write")
    assert not paths.is_allowed(os.path.dirname(outside), "read")
    roots = paths.list_roots()
    kinds = {r["kind"] for r in roots}
    assert "output" in kinds and "allowed" in kinds and "drive" not in kinds
    _reset(allow_any_path=True)
    kinds = {r["kind"] for r in paths.list_roots()}
    assert "drive" in kinds and "home" in kinds
    _reset()


def test_resolve_folder_relative_and_empty():
    _reset()
    d = paths.comfy_dirs()
    assert paths.resolve_folder("", "write") == os.path.abspath(d["output"])
    assert paths.resolve_folder("shots/sh010", "write") == os.path.abspath(os.path.join(d["output"], "shots", "sh010"))
    os.makedirs(os.path.join(d["input"], "plates"), exist_ok=True)
    assert paths.resolve_folder("plates", "read") == os.path.abspath(os.path.join(d["input"], "plates"))
    assert paths.resolve_folder("nope", "read") == os.path.abspath(os.path.join(d["output"], "nope"))
    assert paths.resolve_folder('"' + d["output"] + '"', "write") == os.path.abspath(d["output"])


def test_lock_permissions_blocks_ui_changes():
    _reset()
    config.save({**config.load(), "lock_permissions": True})
    try:
        cfg = config.get()
        assert "allow_any_path" in cfg["locked_keys"]
        try:
            config.update({"allow_any_path": True})
            assert False
        except PermissionError:
            pass
    finally:
        config.save({**config.load(), "lock_permissions": False})
    assert config.get()["allow_any_path"] is False


def test_update_and_persist():
    _reset()
    out = config.update({"allowed_roots": "C:\\a;F:\\b\n E:\\c ", "io_threads": 3})
    assert out["allowed_roots"] == ["C:\\a", "F:\\b", "E:\\c"] and config.io_threads() == 3
    assert os.path.isfile(config.config_path())
    _reset()
