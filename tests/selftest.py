# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Runner de tests sin dependencias (no necesita pytest ni ComfyUI, pero sí torch/numpy/PIL,
opencv-python y OpenEXR: usa el Python de tu ComfyUI).

Uso:
    python tests/selftest.py            # todos
    python tests/selftest.py codecs     # solo los módulos cuyo nombre contenga 'codecs'

Si OpenEXR está instalado en otra carpeta: SEQUENCE_IO_EXTRA_PYTHONPATH=<carpeta>.
Sale con código != 0 si algún test falla.
"""
import importlib
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MODULES = ["test_sequence", "test_paths", "test_codecs", "test_nodes", "test_routes"]


def run(filters):
    passed = failed = 0
    failures = []
    for name in MODULES:
        if filters and not any(f in name for f in filters):
            continue
        try:
            mod = importlib.import_module(name)
        except Exception:  # noqa: BLE001
            failed += 1
            failures.append((name, traceback.format_exc()))
            print(f"  FAIL  {name} (import)")
            continue
        for fn_name in sorted(n for n in dir(mod) if n.startswith("test_")):
            fn = getattr(mod, fn_name)
            label = f"{name}.{fn_name}"
            t0 = time.perf_counter()
            try:
                fn()
                passed += 1
                print(f"  PASS  {label}  ({time.perf_counter() - t0:.2f}s)")
            except Exception:  # noqa: BLE001
                failed += 1
                failures.append((label, traceback.format_exc()))
                print(f"  FAIL  {label}")
    print(f"\n{passed} passed, {failed} failed")
    for label, tb in failures:
        print(f"\n--- {label} ---\n{tb}")
    return failed == 0


if __name__ == "__main__":
    sys.exit(0 if run(sys.argv[1:]) else 1)
