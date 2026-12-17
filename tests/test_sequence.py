# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Tests de detección de secuencias, plantillas de nombre y selección de frames."""
import os
import tempfile

import _fake

seq = _fake.mod("sequence")


def _touch(folder, names):
    for n in names:
        with open(os.path.join(folder, n), "wb") as fh:
            fh.write(b"x" * 10)


def test_split_stem():
    assert seq.split_stem("render_0001") == ("render_", "0001", "")
    assert seq.split_stem("shot010_v002.1001") == ("shot010_v002.", "1001", "")
    assert seq.split_stem("img_0001_alpha") == ("img_", "0001", "_alpha")
    assert seq.split_stem("noframes") is None


def test_parse_template_and_build():
    assert seq.parse_template("frame_####") == ("frame_", 4, "", None)
    assert seq.parse_template("render.####.exr") == ("render.", 4, "", "exr")
    assert seq.parse_template("render") == ("render_", 4, "", None)
    assert seq.parse_template("") == ("frame_", 4, "", None)
    assert seq.build_filename("frame_####", 7, "png") == "frame_0007.png"
    assert seq.build_filename("a.####.exr", 12345, "png") == "a.12345.exr"
    assert seq.build_filename("shot_v01", 3, "jpg") == "shot_v01_0003.jpg"


def test_scan_groups_sequences():
    d = tempfile.mkdtemp()
    _touch(d, [f"render_{i:04d}.png" for i in range(1, 6)] + ["render_0007.png"]
              + [f"beauty.{i}.exr" for i in range(1001, 1004)] + ["single.png", "notes.txt", "loose_9.png"])
    seqs = seq.scan_folder(d, ("png", "exr"))
    patterns = {s.pattern: s for s in seqs}
    assert "render_####.png" in patterns
    r = patterns["render_####.png"]
    assert r.count == 6 and r.first == 1 and r.last == 7 and r.missing == [6]
    assert "beauty.####.exr" in patterns and patterns["beauty.####.exr"].count == 3  # 1001-1003 sin ceros => ####
    assert "loose_#.png" in patterns  # un solo fichero de 1 dígito
    assert "*.png" in patterns and patterns["*.png"].frames[0].name == "single.png"
    # la más larga va primero
    assert seqs[0].pattern == "render_####.png"


def test_padding_inference():
    inf = seq._infer_padding
    assert inf(["0001", "0002"]) == 4
    assert inf(["1001", "1002"]) == 4
    assert inf(["1", "2", "10", "120"]) == 1
    assert inf(["998", "999", "1000", "1001"]) == 1
    assert inf(["0998", "0999", "1000", "1001"]) == 4
    assert inf(["001", "002", "1000"]) == 3
    assert inf(["7"]) == 1
    assert inf(["1", "10"], template_pad=4) == 4
    d = tempfile.mkdtemp()
    _touch(d, [f"u_{i}.png" for i in range(8, 13)])  # 8..12: longitudes mixtas sin ceros => sin relleno
    s = seq.scan_folder(d, ("png",))[0]
    assert s.pattern == "u_#.png" and [f.number for f in s.frames] == [8, 9, 10, 11, 12]
    assert seq.scan_folder(d, ("png",), "u_#.png")[0].count == 5


def test_scan_with_template_and_glob():
    d = tempfile.mkdtemp()
    _touch(d, [f"a_{i:04d}.png" for i in range(3)] + [f"b_{i:04d}.png" for i in range(2)])
    only_b = seq.scan_folder(d, ("png",), "b_####.png")
    assert len(only_b) == 1 and only_b[0].prefix == "b_" and only_b[0].count == 2
    glob_b = seq.scan_folder(d, ("png",), "b_*")
    assert len(glob_b) == 1 and glob_b[0].count == 2
    chosen, others = seq.select_sequence(d, ("png",), "*")
    assert chosen.prefix == "a_" and len(others) == 1
    try:
        seq.select_sequence(d, ("exr",), "*")
        assert False, "debería fallar"
    except FileNotFoundError:
        pass


def test_frame_range_parsing():
    assert seq.parse_frame_range("") == (None, None)
    assert seq.parse_frame_range("1001-1100") == (1001, 1100)
    assert seq.parse_frame_range("1001-") == (1001, None)
    assert seq.parse_frame_range("-50") == (None, 50)
    assert seq.parse_frame_range("7") == (7, 7)
    for bad in ("abc", "10-5", "-"):
        try:
            seq.parse_frame_range(bad)
            assert False, bad
        except ValueError:
            pass


def test_apply_selection_gaps_and_slicing():
    d = tempfile.mkdtemp()
    _touch(d, [f"f_{i:03d}.png" for i in (1, 2, 3, 5, 6)])
    s = seq.scan_folder(d, ("png",))[0]
    try:
        seq.apply_selection(s, missing="error")
        assert False
    except FileNotFoundError as exc:
        assert "4" in str(exc)
    skipped = seq.apply_selection(s, missing="skip")
    assert [f.number for f in skipped] == [1, 2, 3, 5, 6]
    held = seq.apply_selection(s, missing="hold_previous")
    assert [f.number for f in held] == [1, 2, 3, 4, 5, 6]
    assert held[3].hold_of == "f_003.png" and held[3].path.endswith("f_003.png")
    ranged = seq.apply_selection(s, frame_range="2-5", missing="skip")
    assert [f.number for f in ranged] == [2, 3, 5]
    stepped = seq.apply_selection(s, skip_first=1, step=2, count=2, missing="skip")
    assert [f.number for f in stepped] == [2, 5]
    try:
        seq.apply_selection(s, skip_first=99, missing="skip")
        assert False
    except ValueError:
        pass


def test_signature_changes_with_files():
    d = tempfile.mkdtemp()
    _touch(d, ["x_0001.png", "x_0002.png"])
    s1 = seq.scan_folder(d, ("png",))[0]
    sig1 = seq.selection_signature(s1.frames, "a")
    assert sig1 == seq.selection_signature(seq.scan_folder(d, ("png",))[0].frames, "a")
    assert sig1 != seq.selection_signature(s1.frames, "b")
    _touch(d, ["x_0003.png"])
    assert sig1 != seq.selection_signature(seq.scan_folder(d, ("png",))[0].frames, "a")
