# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Utilidades compartidas por loader y saver: pool de hilos con cancelación, barra de progreso,
guarda de memoria y salida VIDEO (comfy_api). Todo lo que depende de ComfyUI se importa de forma
perezosa/protegida para poder ejecutar los tests fuera de ComfyUI.
"""
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import torch

from . import config

log = logging.getLogger("SequenceIO")

try:
    import comfy.utils as _comfy_utils
except Exception:  # pragma: no cover
    _comfy_utils = None

try:
    import comfy.model_management as _mm
except Exception:  # pragma: no cover
    _mm = None

try:
    from comfy_api.latest import VideoComponents, VideoFromComponents
    VIDEO_AVAILABLE = True
except Exception:  # pragma: no cover
    VideoComponents = VideoFromComponents = None
    VIDEO_AVAILABLE = False

try:
    from comfy.cli_args import args as _cli_args
except Exception:  # pragma: no cover
    _cli_args = None


def metadata_disabled():
    return bool(getattr(_cli_args, "disable_metadata", False))


class _DummyProgress:
    def __init__(self, total):
        self.total = total
        self.current = 0

    def update(self, n=1):
        self.current += n


def progress_bar(total):
    if _comfy_utils is not None and hasattr(_comfy_utils, "ProgressBar"):
        return _comfy_utils.ProgressBar(total)
    return _DummyProgress(total)


def check_interrupt():
    if _mm is not None:
        _mm.throw_exception_if_processing_interrupted()


class Cancelled(Exception):
    """Trabajo cancelado por el usuario (segundo plano)."""


def _in_inference_mode(fn):
    """ComfyUI ejecuta los nodos bajo `torch.inference_mode()`, que es LOCAL AL HILO: los tensores
    creados en el hilo principal son "inference tensors" y modificarlos in-place desde un hilo
    trabajador sin ese modo lanza RuntimeError. Cada tarea entra en inference_mode por su cuenta."""
    def run():
        with torch.inference_mode():
            return fn()
    return run


def run_parallel(tasks, threads=None, on_done=None, cancel_check=None):
    """Ejecuta `tasks` (callables sin argumentos) en un pool de hilos.

    Los resultados se consumen EN ORDEN desde el hilo llamador, que es quien llama a `on_done(i)`
    (p. ej. la barra de progreso de ComfyUI, que además lanza la excepción de interrupción). Ante
    cualquier excepción o cancelación se anulan los trabajos pendientes y se espera a los que estén
    en curso antes de propagar. Devuelve el número de tareas completadas.
    """
    if not tasks:
        return 0
    threads = threads or config.io_threads()
    threads = max(1, min(int(threads), len(tasks)))
    ex = ThreadPoolExecutor(max_workers=threads, thread_name_prefix="SequenceIO")
    futures = []
    completed = 0
    try:
        futures = [ex.submit(_in_inference_mode(t)) for t in tasks]
        for i, fut in enumerate(futures):
            fut.result()  # re-lanza la excepción del hilo trabajador
            completed += 1
            if on_done is not None:
                on_done(i)
            if cancel_check is not None and cancel_check():
                raise Cancelled()
    except Cancelled:
        for f in futures:
            f.cancel()
        ex.shutdown(wait=True, cancel_futures=True)
        return completed
    except BaseException:
        for f in futures:
            f.cancel()
        ex.shutdown(wait=True, cancel_futures=True)
        raise
    ex.shutdown(wait=True)
    return completed


def human_bytes(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def memory_guard(bytes_needed, what="la secuencia"):
    """Aborta si `bytes_needed` no cabe en la RAM disponible (desactivable en config.json)."""
    if not config.get().get("memory_guard", True):
        return
    try:
        import psutil
        avail = psutil.virtual_memory().available
    except Exception:
        return
    if bytes_needed > avail:
        raise MemoryError(
            f"Sequence IO: cargar {what} necesita {human_bytes(bytes_needed)} en RAM y solo hay "
            f"{human_bytes(avail)} disponibles. Reduce frame_count, usa frame_step/frame_range para "
            "trabajar por tramos, o desactiva `memory_guard` en config.json bajo tu responsabilidad."
        )
    if bytes_needed > avail * 0.8:
        log.warning("[SequenceIO] %s ocupará %s de los %s de RAM libres.", what, human_bytes(bytes_needed), human_bytes(avail))


def make_video(images, fps, alpha=None):
    """Objeto VIDEO de ComfyUI a partir del lote de imágenes (sin copiar memoria)."""
    if not VIDEO_AVAILABLE:
        return None
    frame_rate = Fraction(float(fps) if fps and fps > 0 else 24.0).limit_denominator(100000)
    kwargs = {"images": images, "frame_rate": frame_rate, "audio": None}
    if alpha is not None and "alpha" in getattr(VideoComponents, "__dataclass_fields__", {}):
        kwargs["alpha"] = alpha
    return VideoFromComponents(VideoComponents(**kwargs))


def temp_dir():
    try:
        import folder_paths
        base = folder_paths.get_temp_directory()
    except Exception:
        import tempfile
        base = os.path.join(tempfile.gettempdir(), "comfyui_temp")
    path = os.path.join(base, "sequence_io")
    os.makedirs(path, exist_ok=True)
    return path


def sidecar_path(folder, prefix):
    """Ruta del JSON de metadatos de la secuencia: `<prefix>sequence.json` (o `sequence.json`)."""
    name = f"{prefix}sequence.json" if prefix else "sequence.json"
    return os.path.join(folder, name)
