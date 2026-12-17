# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Detección y selección de secuencias de imágenes (`nombre_0001.ext`, `nombre.1001.ext`, ...).

Una *secuencia* agrupa los ficheros de una carpeta que comparten prefijo, sufijo, extensión y
relleno de ceros, y se diferencian solo en el número de frame (el ÚLTIMO grupo de dígitos del
nombre). Los ficheros sin número se agrupan en una secuencia "sin numerar" ordenada de forma
natural, para poder cargar carpetas que no siguen ninguna convención.
"""
import fnmatch
import hashlib
import os
import re
from dataclasses import dataclass, field

FRAME_RE = re.compile(r"^(?P<prefix>.*?)(?P<num>\d+)(?P<suffix>\D*)$")
HASHES_RE = re.compile(r"#+")
_NAT_RE = re.compile(r"(\d+)")


def natural_key(name):
    return [int(t) if t.isdigit() else t.lower() for t in _NAT_RE.split(name)]


def split_stem(stem):
    """'render_0001' -> ('render_', '0001', ''). None si no hay dígitos."""
    m = FRAME_RE.match(stem)
    if not m:
        return None
    return m.group("prefix"), m.group("num"), m.group("suffix")


@dataclass
class FrameFile:
    number: int | None
    name: str
    path: str
    size: int
    mtime: float
    hold_of: str | None = None  # frame "mantenido" (missing_frames=hold_previous): nombre del origen


@dataclass
class Sequence:
    folder: str
    prefix: str
    suffix: str
    ext: str          # minúsculas, sin punto
    padding: int      # 0 => sin numerar
    frames: list = field(default_factory=list)  # FrameFile ordenados

    @property
    def count(self):
        return len(self.frames)

    @property
    def first(self):
        return self.frames[0].number if self.frames else None

    @property
    def last(self):
        return self.frames[-1].number if self.frames else None

    @property
    def numbered(self):
        return self.padding > 0

    @property
    def missing(self):
        if not self.numbered or not self.frames:
            return []
        have = {f.number for f in self.frames}
        return [n for n in range(self.first, self.last + 1) if n not in have]

    @property
    def pattern(self):
        if not self.numbered:
            return f"*.{self.ext}"
        return f"{self.prefix}{'#' * self.padding}{self.suffix}.{self.ext}"

    @property
    def size_bytes(self):
        return sum(f.size for f in self.frames)

    def signature(self):
        h = hashlib.sha256()
        h.update(self.pattern.encode("utf-8", "replace"))
        for f in self.frames:
            h.update(f"{f.name}|{f.size}|{int(f.mtime)}\n".encode("utf-8", "replace"))
        return h.hexdigest()

    def to_dict(self):
        return {
            "pattern": self.pattern, "prefix": self.prefix, "suffix": self.suffix, "ext": self.ext,
            "padding": self.padding, "count": self.count, "first": self.first, "last": self.last,
            "missing": len(self.missing), "first_file": self.frames[0].path if self.frames else None,
            "size_bytes": self.size_bytes,
        }


def _matches(name, pattern):
    """Glob sin distinguir mayúsculas en todos los sistemas (`*.EXR` encuentra `a.exr` también en Linux)."""
    if not pattern or pattern == "*":
        return True
    return fnmatch.fnmatchcase(name.lower(), pattern.lower())


def parse_template(template):
    """'render_####' -> ('render_', 4, '', None). Con extensión: 'a.####.exr' -> ('a.', 4, '', 'exr').

    Sin '#': se añade '_####' ('render' -> 'render_', 4, ''). Se usa el ÚLTIMO grupo de '#'.
    """
    template = str(template or "").strip()
    ext = None
    m_ext = re.search(r"\.([A-Za-z0-9]{2,5})$", template)
    if m_ext and "#" in template:
        ext = m_ext.group(1).lower()
        template = template[: m_ext.start()]
    if not template:
        template = "frame_####"
    runs = list(HASHES_RE.finditer(template))
    if not runs:
        return template + "_", 4, "", ext
    run = runs[-1]
    return template[: run.start()], run.end() - run.start(), template[run.end():], ext


def build_filename(template, number, ext):
    prefix, padding, suffix, t_ext = parse_template(template)
    ext = (t_ext or ext).lstrip(".")
    return f"{prefix}{int(number):0{padding}d}{suffix}.{ext}"


def scan_folder(folder, exts, pattern="*"):
    """Agrupa los ficheros de `folder` (extensiones `exts`) en secuencias.

    `pattern`: glob (`render_*.exr`) o plantilla con '#' (`render_####.exr`, como la devuelve el explorador).
    """
    exts = {e.lower().lstrip(".") for e in exts}
    template = parse_template(pattern) if pattern and "#" in pattern else None
    groups = {}
    try:
        entries = list(os.scandir(folder))
    except FileNotFoundError:
        raise FileNotFoundError(f"La carpeta no existe: {folder}")
    except PermissionError:
        raise PermissionError(f"Sin permiso para listar: {folder}")
    for e in entries:
        try:
            if not e.is_file():
                continue
        except OSError:
            continue
        name = e.name
        stem, dot, ext = name.rpartition(".")
        if not dot or ext.lower() not in exts:
            continue
        ext = ext.lower()
        parts = split_stem(stem)
        if template:
            t_prefix, t_pad, t_suffix, t_ext = template
            if t_ext and t_ext != ext:
                continue
            if not parts:
                continue
            p, num, s = parts
            if p != t_prefix or s != t_suffix:
                continue
            if len(num) != t_pad and not (len(num) > t_pad and num[0] != "0"):
                continue
        elif not _matches(name, pattern):
            continue
        try:
            st = e.stat()
        except OSError:
            continue
        if parts:
            p, num, s = parts
            key = (p, s, ext)
            number = int(num)
        else:
            key = ("", "", ext)
            num = ""
            number = None
        groups.setdefault(key, []).append(
            (num, FrameFile(number, name, os.path.join(folder, name), st.st_size, st.st_mtime))
        )

    seqs = []
    for (p, s, ext), items in groups.items():
        files = [f for _, f in items]
        if not items[0][0]:  # sin numerar
            files.sort(key=lambda f: natural_key(f.name))
            seqs.append(Sequence(folder, p, s, ext, 0, files))
            continue
        pad = _infer_padding([num for num, _ in items], template[1] if template else None)
        files.sort(key=lambda f: (f.number, f.name))
        seqs.append(Sequence(folder, p, s, ext, pad, files))
    seqs.sort(key=lambda sq: (-sq.count, sq.pattern))
    return seqs


def _infer_padding(nums, template_pad=None):
    """Relleno de ceros de un grupo de números (como cadenas).

    - Todos con la misma longitud  => esa longitud (vale para 0001-0100 y para 1001-1100).
    - Longitudes distintas y alguno con cero inicial => la menor longitud con cero inicial (0999 -> 1000).
    - Longitudes distintas sin ceros iniciales => 1 (sin relleno: 1, 2, ..., 120).
    """
    if template_pad:
        return template_pad
    lengths = {len(n) for n in nums}
    if len(lengths) == 1:
        return lengths.pop()
    zero_led = [len(n) for n in nums if len(n) > 1 and n[0] == "0"]
    return min(zero_led) if zero_led else 1


def select_sequence(folder, exts, pattern="*"):
    """Elige LA secuencia a cargar: (elegida, otras). Si hay varias candidatas, la más larga."""
    seqs = scan_folder(folder, exts, pattern)
    if not seqs:
        raise FileNotFoundError(
            f"No hay imágenes {'/'.join(sorted(exts))} que coincidan con '{pattern or '*'}' en: {folder}"
        )
    return seqs[0], seqs[1:]


def parse_frame_range(text):
    """'1001-1100' -> (1001, 1100); '1001-' -> (1001, None); '-50' -> (None, 50); '' -> (None, None)."""
    text = str(text or "").strip().replace(" ", "")
    if not text:
        return None, None
    if text.isdigit():
        n = int(text)
        return n, n
    m = re.match(r"^(\d*)-(\d*)$", text)
    if not m or (not m.group(1) and not m.group(2)):
        raise ValueError(f"Rango de frames no válido: '{text}' (usa 'inicio-fin', 'inicio-' o '-fin')")
    lo = int(m.group(1)) if m.group(1) else None
    hi = int(m.group(2)) if m.group(2) else None
    if lo is not None and hi is not None and hi < lo:
        raise ValueError(f"Rango de frames no válido: '{text}' (fin < inicio)")
    return lo, hi


def apply_selection(seq, frame_range="", skip_first=0, count=0, step=1, missing="error"):
    """Lista final de FrameFile a cargar tras aplicar rango, huecos, salto inicial, paso y límite."""
    frames = list(seq.frames)
    lo, hi = parse_frame_range(frame_range)
    if lo is not None or hi is not None:
        if not seq.numbered:
            raise ValueError("frame_range requiere una secuencia numerada (los ficheros no llevan número de frame).")
        frames = [f for f in frames if (lo is None or f.number >= lo) and (hi is None or f.number <= hi)]
        if not frames:
            raise ValueError(f"Ningún frame de '{seq.pattern}' cae dentro del rango {frame_range} "
                             f"(disponibles: {seq.first}-{seq.last}).")
    if seq.numbered and frames:
        have = {f.number: f for f in frames}
        gaps = [n for n in range(frames[0].number, frames[-1].number + 1) if n not in have]
        if gaps:
            if missing == "error":
                shown = ", ".join(str(n) for n in gaps[:20]) + (" ..." if len(gaps) > 20 else "")
                raise FileNotFoundError(
                    f"Faltan {len(gaps)} frame(s) en '{seq.pattern}': {shown}. "
                    "Usa missing_frames = skip / hold_previous para ignorarlos o mantener el anterior."
                )
            if missing == "hold_previous":
                full = []
                prev = None
                for n in range(frames[0].number, frames[-1].number + 1):
                    f = have.get(n)
                    if f is None:
                        f = FrameFile(n, prev.name, prev.path, prev.size, prev.mtime, hold_of=prev.name)
                    else:
                        prev = f
                    full.append(f)
                frames = full
            # 'skip': se deja tal cual (sin los huecos)
    step = max(1, int(step or 1))
    skip_first = max(0, int(skip_first or 0))
    frames = frames[skip_first::step]
    if count and int(count) > 0:
        frames = frames[: int(count)]
    if not frames:
        raise ValueError("La selección no deja ningún frame (revisa skip_first_frames / frame_count / frame_step).")
    return frames


def selection_signature(frames, extra=""):
    h = hashlib.sha256()
    h.update(str(extra).encode("utf-8", "replace"))
    for f in frames:
        h.update(f"{f.path}|{f.size}|{int(f.mtime)}|{f.hold_of or ''}\n".encode("utf-8", "replace"))
    return h.hexdigest()
