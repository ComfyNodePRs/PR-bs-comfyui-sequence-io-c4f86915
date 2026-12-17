# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Resolución y control de acceso a rutas del HOST (la máquina donde corre ComfyUI).

Modelo de permisos (ver `config.py`):
  - Sin permiso especial: lectura en output/input/temp de ComfyUI, escritura solo en output,
    más las `allowed_roots` (lectura + escritura).
  - `allow_any_path = True`: cualquier carpeta del sistema.

Todas las rutas se normalizan a absolutas y se comparan también por su `realpath` (enlaces /
junctions), de modo que `..` o enlaces no permiten escapar de las raíces autorizadas.
"""
import os
import string
import sys

from . import config

# Puntos de montaje habituales que se ofrecen como raíces en hosts POSIX (solo si existen).
POSIX_MOUNT_ROOTS = ("/Volumes", "/mnt", "/media", "/run/media", "/srv", "/data")


def comfy_dirs():
    """Carpetas de ComfyUI. Fuera de ComfyUI (tests) usa `./output|input|temp` del cwd."""
    try:
        import folder_paths
        return {
            "output": os.path.abspath(folder_paths.get_output_directory()),
            "input": os.path.abspath(folder_paths.get_input_directory()),
            "temp": os.path.abspath(folder_paths.get_temp_directory()),
        }
    except Exception:
        cwd = os.getcwd()
        return {"output": os.path.join(cwd, "output"), "input": os.path.join(cwd, "input"),
                "temp": os.path.join(cwd, "temp")}


def normalize(path):
    path = os.path.expanduser(str(path or "").strip().strip('"'))
    return os.path.abspath(path)


CASE_INSENSITIVE_FS = os.name == "nt" or sys.platform == "darwin"


def _norm(p):
    """Forma canónica para COMPARAR rutas: normpath + sin distinguir mayúsculas donde el sistema de
    ficheros tampoco lo hace (Windows, macOS por defecto)."""
    p = os.path.normpath(p)
    return os.path.normcase(p).lower() if CASE_INSENSITIVE_FS else p


def _same_or_under(path, root):
    """¿`path` está dentro de `root` (o es `root`)? Compara abspath y realpath (enlaces/junctions)."""

    candidates_p = {_norm(path)}
    candidates_r = {_norm(root)}
    try:
        candidates_p.add(_norm(os.path.realpath(path)))
        candidates_r.add(_norm(os.path.realpath(root)))
    except OSError:
        pass
    for p in candidates_p:
        for r in candidates_r:
            try:
                if os.path.commonpath([p, r]) == r:
                    return True
            except ValueError:  # unidades distintas en Windows
                continue
    return False


def allowed_roots(mode="read"):
    """Raíces permitidas para `mode` ('read'|'write'). None => todo el sistema."""
    cfg = config.get()
    if cfg.get("allow_any_path"):
        return None
    dirs = comfy_dirs()
    roots = [dirs["output"]] if mode == "write" else [dirs["output"], dirs["input"], dirs["temp"]]
    roots += [normalize(p) for p in cfg.get("allowed_roots", [])]
    return roots


def is_allowed(path, mode="read"):
    roots = allowed_roots(mode)
    if roots is None:
        return True
    path = normalize(path)
    return any(_same_or_under(path, r) for r in roots)


def check_allowed(path, mode="read"):
    """Devuelve la ruta normalizada o lanza PermissionError con un mensaje accionable."""
    path = normalize(path)
    if is_allowed(path, mode):
        return path
    verb = "escribir en" if mode == "write" else "leer"
    raise PermissionError(
        f"Sequence IO: no está permitido {verb} '{path}'. Está fuera de las carpetas de ComfyUI. "
        "Activa 'Allow any folder on this host' en el explorador de carpetas del nodo, o añade la carpeta "
        "a `allowed_roots` en <carpeta user de ComfyUI>/default/sequence_io/config.json; vale en la siguiente ejecución."
    )


def resolve_folder(folder, mode="read"):
    """Convierte lo que escribe el usuario en una ruta absoluta permitida.

    - vacío  => carpeta output de ComfyUI.
    - relativa => bajo output (escritura) o bajo input si existe ahí, si no bajo output (lectura).
    - absoluta => tal cual.
    """
    folder = str(folder or "").strip().strip('"')
    dirs = comfy_dirs()
    if not folder:
        path = dirs["output"]
    elif os.path.isabs(os.path.expanduser(folder)) or (
        os.name == "nt" and (folder.startswith("\\\\") or folder.startswith("//"))
    ):
        path = normalize(folder)
    else:
        if mode == "read" and os.path.exists(os.path.join(dirs["input"], folder)):
            path = normalize(os.path.join(dirs["input"], folder))
        else:
            path = normalize(os.path.join(dirs["output"], folder))
    return check_allowed(path, mode)


def is_writable(path):
    try:
        return os.access(path, os.W_OK)
    except OSError:
        return False


def list_roots():
    """Puntos de partida para el explorador de carpetas (según permisos)."""
    cfg = config.get()
    dirs = comfy_dirs()
    out = []
    seen = set()

    def add(name, path, kind):
        p = normalize(path)
        key = _norm(p)
        if key in seen or not os.path.isdir(p):
            return
        seen.add(key)
        out.append({"name": name, "path": p, "kind": kind, "writable": is_writable(p)})

    add("ComfyUI output", dirs["output"], "output")
    add("ComfyUI input", dirs["input"], "input")
    add("ComfyUI temp", dirs["temp"], "temp")
    for p in cfg.get("allowed_roots", []):
        add(os.path.basename(normalize(p)) or normalize(p), p, "allowed")
    if cfg.get("allow_any_path"):
        if os.name == "nt":
            for d in windows_drives():
                add(d, d, "drive")
        else:
            add("/", "/", "drive")
            for mount in POSIX_MOUNT_ROOTS:
                add(mount, mount, "mount")
        add("~ (home)", os.path.expanduser("~"), "home")
    return out


def windows_drives():
    """Unidades disponibles en Windows ('C:\\', 'E:\\', ...)."""
    drives = []
    if hasattr(os, "listdrives"):  # Python >= 3.12
        try:
            drives = list(os.listdrives())
        except OSError:
            drives = []
    if not drives:
        drives = [f"{c}:\\" for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]
    return drives
