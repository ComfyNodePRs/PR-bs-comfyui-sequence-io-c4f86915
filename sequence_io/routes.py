# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Rutas HTTP para el explorador de carpetas, la configuración de permisos y la cola en segundo plano.

Todas las operaciones de disco se ejecutan en un hilo (`asyncio.to_thread`) para no bloquear el
bucle de eventos de ComfyUI (una unidad de red lenta no congela la interfaz). Todas respetan el
mismo modelo de permisos que los nodos (`paths.is_allowed`).

  GET  /sequence_io/config              -> permisos efectivos + backend disponible
  POST /sequence_io/config              {allow_any_path?, allowed_roots?}   (403 si está bloqueado)
  GET  /sequence_io/browse?path=&exts=  -> subcarpetas + secuencias detectadas (path vacío = raíces)
  POST /sequence_io/mkdir               {path, name}
  GET  /sequence_io/thumb?path=&size=   -> JPEG miniatura de un frame
  GET  /sequence_io/jobs                -> trabajos en segundo plano
  POST /sequence_io/jobs/cancel         {id}
"""
import asyncio
import logging
import os
import sys

from aiohttp import web
from server import PromptServer

from . import codecs, config, jobs, paths, sequence, thumbs

log = logging.getLogger("SequenceIO")
routes = PromptServer.instance.routes

ALL_EXTS = ("png", "jpg", "jpeg", "exr")
# Carpetas de sistema que solo meten ruido al explorar (Windows y POSIX); los dotfolders también se ocultan.
HIDDEN_DIRS = {"$recycle.bin", "system volume information", "__pycache__", "lost+found", "proc", "sys", "dev"}
MAX_SEQUENCES = 60


def _err(msg, status=400):
    return web.json_response({"error": str(msg)}, status=status)


def _public_config():
    cfg = config.get()
    return {
        "allow_any_path": bool(cfg.get("allow_any_path")),
        "allowed_roots": cfg.get("allowed_roots", []),
        "locked_keys": cfg.get("locked_keys", []),
        "lock_permissions": bool(cfg.get("lock_permissions")),
        "io_threads": config.io_threads(),
        "memory_guard": bool(cfg.get("memory_guard", True)),
        "thumbnail_size": int(cfg.get("thumbnail_size", 192)),
        "comfy_dirs": paths.comfy_dirs(),
        "platform": os.name,          # 'nt' | 'posix'
        "system": sys.platform,       # 'win32' | 'linux' | 'darwin'
        "separator": os.sep,
        "backend": codecs.backend_info(),
    }


def _parse_exts(raw):
    exts = [e.strip().lower().lstrip(".") for e in (raw or "").split(",") if e.strip()]
    exts = [e for e in exts if e in ALL_EXTS]
    return exts or list(ALL_EXTS)


def _browse(path, exts):
    if not path:
        return {"path": "", "parent": None, "is_root_list": True, "roots": paths.list_roots(), "dirs": [],
                "sequences": [], "writable": False, "can_write": False}
    # Misma resolución que los nodos: relativa => output (o input si existe ahí), '~', variables de entorno...
    p = paths.resolve_folder(path, "read")  # PermissionError si está fuera de las raíces permitidas
    if os.path.isfile(p):
        p = os.path.dirname(p)
    if not os.path.isdir(p):
        raise FileNotFoundError(f"No es una carpeta: {p}")
    dirs = []
    try:
        with os.scandir(p) as it:
            for e in it:
                try:
                    if not e.is_dir():
                        continue
                except OSError:
                    continue
                if e.name.startswith(".") or e.name.lower() in HIDDEN_DIRS:
                    continue
                dirs.append({"name": e.name, "path": os.path.join(p, e.name)})
    except PermissionError:
        raise PermissionError(f"Sin permiso para listar: {p}")
    dirs.sort(key=lambda d: sequence.natural_key(d["name"]))
    seqs = []
    for sq in sequence.scan_folder(p, exts)[:MAX_SEQUENCES]:
        d = sq.to_dict()
        try:
            w, h = codecs.image_size(sq.frames[0].path)
            d["width"], d["height"] = w, h
        except Exception:  # noqa: BLE001
            d["width"] = d["height"] = None
        seqs.append(d)
    parent = os.path.dirname(p)
    if parent == p:
        parent = ""
    return {
        "path": p, "parent": parent, "is_root_list": False, "roots": paths.list_roots(), "dirs": dirs, "sequences": seqs,
        "writable": paths.is_writable(p) and paths.is_allowed(p, "write"), "can_write": paths.is_allowed(p, "write"),
    }


def _mkdir(path, name):
    p = paths.normalize(path)
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError("Nombre de carpeta no válido.")
    if not os.path.isdir(p):
        raise FileNotFoundError(f"No es una carpeta: {p}")
    target = os.path.join(p, name)
    paths.check_allowed(target, "write")
    os.makedirs(target, exist_ok=True)
    return target


@routes.get("/sequence_io/config")
async def get_config(request):
    return web.json_response(_public_config())


@routes.post("/sequence_io/config")
async def post_config(request):
    try:
        body = await request.json()
    except Exception:
        return _err("JSON no válido")
    try:
        await asyncio.to_thread(config.update, body)
    except PermissionError as exc:
        return _err(exc, 403)
    except (TypeError, ValueError) as exc:
        return _err(exc)
    return web.json_response(_public_config())


@routes.get("/sequence_io/browse")
async def browse(request):
    path = request.query.get("path", "")
    exts = _parse_exts(request.query.get("exts", ""))
    try:
        data = await asyncio.to_thread(_browse, path, exts)
    except PermissionError as exc:
        return _err(exc, 403)
    except FileNotFoundError as exc:
        return _err(exc, 404)
    except Exception as exc:  # noqa: BLE001
        log.exception("[SequenceIO] browse")
        return _err(exc, 500)
    data["config"] = _public_config()
    return web.json_response(data)


@routes.post("/sequence_io/mkdir")
async def mkdir(request):
    try:
        body = await request.json()
        target = await asyncio.to_thread(_mkdir, body.get("path", ""), body.get("name", ""))
    except PermissionError as exc:
        return _err(exc, 403)
    except (ValueError, FileNotFoundError) as exc:
        return _err(exc)
    except Exception as exc:  # noqa: BLE001
        return _err(exc, 500)
    return web.json_response({"path": target})


@routes.get("/sequence_io/thumb")
async def thumb(request):
    path = paths.normalize(request.query.get("path", ""))
    try:
        size = max(32, min(1024, int(request.query.get("size", config.get().get("thumbnail_size", 192)))))
    except ValueError:
        size = 192
    ext = path.lower().rsplit(".", 1)[-1] if "." in path else ""
    if ext not in ALL_EXTS or not os.path.isfile(path):
        return _err("Fichero no válido", 404)
    if not paths.is_allowed(os.path.dirname(path), "read"):
        return _err("Fuera de las raíces permitidas", 403)
    try:
        data = await asyncio.to_thread(thumbs.thumbnail, path, size)
    except Exception as exc:  # noqa: BLE001
        return _err(exc, 500)
    return web.Response(body=data, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=120"})


@routes.get("/sequence_io/jobs")
async def list_jobs(request):
    return web.json_response({"jobs": jobs.manager.list()})


@routes.post("/sequence_io/jobs/cancel")
async def cancel_job(request):
    try:
        body = await request.json()
    except Exception:
        return _err("JSON no válido")
    ok = jobs.manager.cancel(str(body.get("id", "")))
    return web.json_response({"ok": ok})


log.info("[SequenceIO] Rutas HTTP registradas (/sequence_io/*)")
