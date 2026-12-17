# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Ajustes persistentes y permisos de Sequence IO.

El fichero `config.json` vive en la carpeta de usuario de ComfyUI (`<user>/default/sequence_io/`)
para sobrevivir a actualizaciones del paquete. Claves:

  - allow_any_path     : True => los nodos pueden leer/escribir en CUALQUIER carpeta del host.
                         False (por defecto) => solo output/input/temp de ComfyUI + `allowed_roots`.
  - allowed_roots      : lista de carpetas raíz extra permitidas (lectura y escritura).
  - lock_permissions   : True => update() no puede cambiar las dos claves anteriores
                         (útil en servidores compartidos; se edita el JSON a mano).
  - io_threads         : hilos de lectura/escritura (0 = automático: min(8, CPUs)).
  - memory_guard       : abortar cargas que no caben en la RAM disponible.
  - thumbnail_size     : reservado para el explorador de carpetas (no se usa en esta versión).

"""
import copy
import json
import logging
import os
import threading

log = logging.getLogger("SequenceIO")

DEFAULTS = {
    "allow_any_path": False,
    "allowed_roots": [],
    "lock_permissions": False,
    "io_threads": 0,
    "memory_guard": True,
    "thumbnail_size": 192,
}

_lock = threading.RLock()
_cache = {"path": None, "mtime": None, "data": None}


def config_dir():
    """Carpeta de datos de este add-on. Fuera de ComfyUI (tests) cae al propio paquete."""
    try:
        import folder_paths  # noqa: WPS433 (import perezoso: solo existe dentro de ComfyUI)
        base = os.path.join(folder_paths.get_user_directory(), "default", "sequence_io")
    except Exception:
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_config")
    return base


def config_path():
    return os.path.join(config_dir(), "config.json")


def _read_file(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError("config.json no es un objeto JSON")
        return data
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001
        log.warning("[SequenceIO] config.json ilegible (%s); usando valores por defecto", exc)
        return {}


def load():
    """Devuelve la configuración guardada en disco con defaults."""
    path = config_path()
    with _lock:
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = None
        if _cache["path"] != path or _cache["mtime"] != mtime or _cache["data"] is None:
            data = copy.deepcopy(DEFAULTS)
            data.update({k: v for k, v in _read_file(path).items() if k in DEFAULTS})
            _cache.update(path=path, mtime=mtime, data=data)
        return copy.deepcopy(_cache["data"])


def save(cfg):
    path = config_path()
    with _lock:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = {k: cfg.get(k, DEFAULTS[k]) for k in DEFAULTS}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
        _cache.update(path=None)  # invalidar
    return data


def get():
    """Configuración EFECTIVA (la de config.json). Añade `locked_keys`."""
    cfg = load()
    locked = set()
    if cfg.get("lock_permissions"):
        locked.update({"allow_any_path", "allowed_roots"})
    cfg["allowed_roots"] = [str(p) for p in (cfg.get("allowed_roots") or []) if str(p).strip()]
    cfg["locked_keys"] = sorted(locked)
    return cfg


def update(partial):
    """Actualiza claves. Rechaza claves bloqueadas (PermissionError)."""
    current = get()
    locked = set(current["locked_keys"])
    disk = load()
    for key, value in (partial or {}).items():
        if key not in DEFAULTS:
            continue
        if key in locked:
            raise PermissionError(f"La clave '{key}' está bloqueada (lock_permissions).")
        if key == "allowed_roots":
            if isinstance(value, str):
                value = [p for p in value.replace("\n", ";").split(";")]
            value = [str(p).strip() for p in (value or []) if str(p).strip()]
        elif key in ("allow_any_path", "lock_permissions", "memory_guard"):
            value = bool(value)
        elif key in ("io_threads", "thumbnail_size"):
            value = int(value)
        disk[key] = value
    save(disk)
    return get()


def io_threads():
    n = int(get().get("io_threads") or 0)
    if n <= 0:
        n = min(8, max(2, (os.cpu_count() or 4)))
    return max(1, min(n, 64))
