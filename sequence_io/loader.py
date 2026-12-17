# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Nodos de carga de secuencias (PNG / JPG / EXR) como un lote IMAGE (+ MASK, VIDEO, fps).

Eficiencia:
  - Se decodifica el primer frame, se reserva UNA sola vez el tensor de salida (N,H,W,3) float32
    y cada hilo escribe su frame directamente en su rebanada (sin listas + torch.stack, que
    duplicarían la memoria).
  - La decodificación (OpenCV / OpenEXR) y las conversiones (numpy / torch) liberan el GIL, así que
    un pool de hilos escala casi linealmente con los núcleos y el disco.
  - `IS_CHANGED` usa nombres + tamaños + mtimes de los ficheros seleccionados: si nada cambió en
    disco, ComfyUI reutiliza la caché y no se vuelve a leer nada.
  - Guarda de memoria: si el lote no cabe en la RAM libre, se aborta con un mensaje claro antes
    de empezar (en vez de dejar la máquina paginando).
"""
import json
import logging
import os

import numpy as np
import torch

from . import codecs, color, common, paths, sequence

log = logging.getLogger("SequenceIO")

CATEGORY = "image/sequence"

_BASE_RETURN_TYPES = ("IMAGE", "MASK") + (("VIDEO",) if common.VIDEO_AVAILABLE else ()) + ("INT", "FLOAT", "STRING")
_BASE_RETURN_NAMES = ("images", "mask") + (("video",) if common.VIDEO_AVAILABLE else ()) + ("frame_count", "fps", "folder")

MASK_PLACEHOLDER = (1, 64, 64)


class SequenceLoaderBase:
    FORMAT = "png"
    EXTS = ("png",)
    CATEGORY = CATEGORY
    FUNCTION = "load"
    RETURN_TYPES = _BASE_RETURN_TYPES
    RETURN_NAMES = _BASE_RETURN_NAMES
    DESCRIPTION = "Loads an image sequence from a folder on the ComfyUI host as an IMAGE batch (like a video)."

    @classmethod
    def format_inputs(cls):
        return {}

    @classmethod
    def INPUT_TYPES(cls):
        req = {
            "folder": ("STRING", {"default": "", "tooltip": "Folder on the ComfyUI host. Use the Browse button. Relative paths resolve inside ComfyUI input/output."}),
            "pattern": ("STRING", {"default": "*", "tooltip": "Glob (render_*.png) or template with # (render_####.png). '*' = auto-detect the longest sequence."}),
            "frame_range": ("STRING", {"default": "", "tooltip": "Frame numbers to load: '1001-1100', '1001-' or '-1100'. Empty = all."}),
            "skip_first_frames": ("INT", {"default": 0, "min": 0, "max": 10_000_000, "tooltip": "Skip this many frames from the start of the selection."}),
            "frame_count": ("INT", {"default": 0, "min": 0, "max": 10_000_000, "tooltip": "Max frames to load (0 = all). Use it to work in chunks on long sequences."}),
            "frame_step": ("INT", {"default": 1, "min": 1, "max": 10_000, "tooltip": "Load every Nth frame."}),
            "fps": ("FLOAT", {"default": 24.0, "min": 0.0, "max": 1000.0, "step": 0.001, "tooltip": "Frame rate of the sequence (passed to the fps / VIDEO outputs). 0 = read it from the sequence metadata (sidecar / PNG / EXR), else 24."}),
            "missing_frames": (["error", "skip", "hold_previous"], {"default": "error", "tooltip": "What to do with gaps in the numbering."}),
            "mask_output": (["alpha", "inverted_alpha"], {"default": "alpha", "tooltip": "alpha = mask is the alpha channel. inverted_alpha = ComfyUI LoadImage convention (1 - alpha)."}),
        }
        req.update(cls.format_inputs())
        return {"required": req}

    # ---------------------------------------------------------------------------------------
    # Selección de ficheros
    # ---------------------------------------------------------------------------------------
    @classmethod
    def _resolve(cls, folder, pattern):
        """Carpeta absoluta permitida + patrón. Si `folder` es la ruta de UN frame (p. ej. pegada desde
        el explorador de archivos), se usa su carpeta y se deduce el patrón de la secuencia."""
        folder_abs = paths.resolve_folder(folder, "read")
        if os.path.isfile(folder_abs):
            name = os.path.basename(folder_abs)
            folder_abs = os.path.dirname(folder_abs)
            stem, _, ext = name.rpartition(".")
            parts = sequence.split_stem(stem)
            if parts and ext.lower() in cls.EXTS:
                p, num, s = parts
                pattern = f"{p}{'#' * len(num)}{s}.{ext.lower()}"
            else:
                pattern = name
        if not os.path.isdir(folder_abs):
            raise FileNotFoundError(f"La carpeta no existe: {folder_abs}")
        return folder_abs, pattern

    @classmethod
    def _prepare(cls, folder, pattern, frame_range, skip_first_frames, frame_count, frame_step, missing_frames):
        folder_abs, pattern = cls._resolve(folder, pattern)
        seq, others = sequence.select_sequence(folder_abs, cls.EXTS, pattern)
        if others:
            log.info("[SequenceIO] %s: varias secuencias en la carpeta; usando '%s' (%d frames). Otras: %s",
                     cls.__name__, seq.pattern, seq.count, ", ".join(o.pattern for o in others[:5]))
        frames = sequence.apply_selection(seq, frame_range, skip_first_frames, frame_count, frame_step, missing_frames)
        return folder_abs, seq, frames

    @classmethod
    def IS_CHANGED(cls, folder="", pattern="*", frame_range="", skip_first_frames=0, frame_count=0, frame_step=1,
                   fps=24.0, missing_frames="error", mask_output="alpha", **opts):
        try:
            _, _, frames = cls._prepare(folder, pattern, frame_range, skip_first_frames, frame_count, frame_step, missing_frames)
            extra = json.dumps({"fps": fps, "mask": mask_output, **opts}, sort_keys=True, default=str)
            return sequence.selection_signature(frames, extra)
        except Exception:
            return float("nan")  # que se re-ejecute y muestre el error real

    @classmethod
    def VALIDATE_INPUTS(cls, folder=None, pattern=None):
        if folder is None:  # entrada conectada a otro nodo: se valida al ejecutar
            return True
        try:
            cls._resolve(folder, pattern or "*")
        except (PermissionError, FileNotFoundError) as exc:
            return str(exc)
        return True

    # ---------------------------------------------------------------------------------------
    # Decodificación (por formato)
    # ---------------------------------------------------------------------------------------
    def _decode(self, path, opts):
        """-> numpy (H,W,C) nativo. Las subclases pueden sobreescribir."""
        return codecs.decode_image(path)

    def _store(self, images_np, masks_np, i, arr, opts):
        """Escribe `arr` (nativo) en la rebanada i de los buffers float32 [0..1]."""
        c = arr.shape[2]
        if arr.dtype == np.uint8:
            scale = np.float32(1.0 / 255.0)
        elif arr.dtype == np.uint16:
            scale = np.float32(1.0 / 65535.0)
        else:
            scale = None
        rgb = arr[:, :, :3] if c >= 3 else arr[:, :, 0:1]  # (H,W,1) se difunde a 3 canales
        if scale is None:
            np.copyto(images_np[i], rgb, casting="unsafe")
        else:
            np.multiply(rgb, scale, out=images_np[i], casting="unsafe")
        if masks_np is not None:
            if c == 4:
                if scale is None:
                    np.copyto(masks_np[i], arr[:, :, 3], casting="unsafe")
                else:
                    np.multiply(arr[:, :, 3], scale, out=masks_np[i], casting="unsafe")
            else:
                masks_np[i].fill(1.0)

    def _post(self, images, masks, i, opts):
        """Ajustes por frame en torch tras almacenar (EXR: alpha, exposición, color, clamp)."""

    def _embedded_fps(self, path):
        return None

    # ---------------------------------------------------------------------------------------
    # Ejecución
    # ---------------------------------------------------------------------------------------
    def load(self, folder, pattern, frame_range, skip_first_frames, frame_count, frame_step, fps,
             missing_frames, mask_output, **opts):
        folder_abs, seq, frames = self._prepare(folder, pattern, frame_range, skip_first_frames, frame_count,
                                                frame_step, missing_frames)
        n = len(frames)
        first = self._decode(frames[0].path, opts)
        if first.ndim != 3:
            raise ValueError(f"Formato de píxeles inesperado en {frames[0].name}: shape {first.shape}")
        h, w, c = first.shape
        has_alpha = c == 4
        needed = n * h * w * 4 * (4 if has_alpha else 3)
        common.memory_guard(needed, f"{n} frames de {w}x{h} ({seq.pattern})")
        log.info("[SequenceIO] Cargando %d frames %s de %dx%d (%s) desde %s", n, self.FORMAT.upper(), w, h,
                 common.human_bytes(needed), folder_abs)

        images = torch.empty((n, h, w, 3), dtype=torch.float32)
        masks = torch.empty((n, h, w), dtype=torch.float32) if has_alpha else None
        images_np = images.numpy()
        masks_np = masks.numpy() if masks is not None else None

        def task(i, path, name, preloaded=None):
            def run():
                arr = preloaded if preloaded is not None else self._decode(path, opts)
                if arr.shape[0] != h or arr.shape[1] != w:
                    raise ValueError(f"El frame '{name}' mide {arr.shape[1]}x{arr.shape[0]} pero el primero mide {w}x{h}. "
                                     "Todos los frames de una secuencia deben tener el mismo tamaño.")
                self._store(images_np, masks_np, i, arr, opts)
                self._post(images, masks, i, opts)
            return run

        tasks = [task(i, f.path, f.name, first if i == 0 else None) for i, f in enumerate(frames)]
        pbar = common.progress_bar(n)
        common.run_parallel(tasks, on_done=lambda i: pbar.update(1))

        fps_val = float(fps or 0.0)
        if fps_val <= 0:
            fps_val = self._resolve_fps(folder_abs, seq, frames[0].path)

        if masks is None:
            mask_out = torch.ones(MASK_PLACEHOLDER) if mask_output == "alpha" else torch.zeros(MASK_PLACEHOLDER)
            alpha_for_video = None
        else:
            alpha_for_video = masks
            mask_out = (1.0 - masks) if mask_output == "inverted_alpha" else masks

        result = [images, mask_out]
        if common.VIDEO_AVAILABLE:
            result.append(common.make_video(images, fps_val, alpha_for_video))
        result += [n, fps_val, folder_abs]
        info = {"folder": folder_abs, "pattern": seq.pattern, "count": n, "width": w, "height": h, "fps": fps_val,
                "alpha": has_alpha, "first": frames[0].number, "last": frames[-1].number, "format": self.FORMAT,
                "bytes": needed}
        return {"ui": {"sequence_io": [info]}, "result": tuple(result)}

    def _resolve_fps(self, folder_abs, seq, first_path):
        for candidate in (common.sidecar_path(folder_abs, seq.prefix), common.sidecar_path(folder_abs, "")):
            try:
                with open(candidate, "r", encoding="utf-8") as fh:
                    value = float(json.load(fh).get("fps") or 0)
                if value > 0:
                    return value
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        try:
            value = self._embedded_fps(first_path)
            if value and value > 0:
                return float(value)
        except Exception:  # noqa: BLE001
            pass
        return 24.0


class LoadPNGSequence(SequenceLoaderBase):
    FORMAT = "png"
    EXTS = ("png",)
    DESCRIPTION = "Loads a PNG sequence (8/16-bit, with or without alpha) as an IMAGE batch + MASK from the alpha channel."

    def _embedded_fps(self, path):
        texts = codecs.read_png_text(path)
        if "fps" in texts:
            return float(texts["fps"])
        if "sequence_io" in texts:
            return float(json.loads(texts["sequence_io"]).get("fps") or 0)
        return None


class LoadJPGSequence(SequenceLoaderBase):
    FORMAT = "jpg"
    EXTS = ("jpg", "jpeg")
    DESCRIPTION = "Loads a JPEG sequence as an IMAGE batch."


class LoadEXRSequence(SequenceLoaderBase):
    FORMAT = "exr"
    EXTS = ("exr",)
    DESCRIPTION = "Loads an OpenEXR sequence (half/float, any compression, layers) with linear->sRGB, exposure and alpha handling."

    @classmethod
    def format_inputs(cls):
        return {
            "layer": ("STRING", {"default": "", "tooltip": "EXR layer to read (e.g. 'diffuse'). Empty = base RGB(A)."}),
            "colorspace": (["linear_to_srgb", "none"], {"default": "linear_to_srgb", "tooltip": "EXR pixels are linear; ComfyUI expects sRGB. 'none' keeps the raw values."}),
            "exposure": ("FLOAT", {"default": 0.0, "min": -20.0, "max": 20.0, "step": 0.1, "tooltip": "Exposure in stops applied before the colorspace conversion."}),
            "clamp": ("BOOLEAN", {"default": True, "tooltip": "Clamp the result to 0..1 (recommended for models). Off keeps HDR values."}),
            "alpha_mode": (["straight", "unpremultiply"], {"default": "straight", "tooltip": "EXR alpha is usually premultiplied; 'unpremultiply' divides RGB by alpha."}),
        }

    def _decode(self, path, opts):
        arr, _ = codecs.decode_exr(path, opts.get("layer", ""))
        return arr

    def _post(self, images, masks, i, opts):
        t = images[i]
        torch.nan_to_num_(t, nan=0.0, posinf=65504.0, neginf=0.0)
        if masks is not None:
            m = masks[i]
            torch.nan_to_num_(m, nan=0.0, posinf=1.0, neginf=0.0)
            if opts.get("alpha_mode") == "unpremultiply":
                t.copy_(color.unpremultiply(t, m))
            m.clamp_(0.0, 1.0)
        exposure = float(opts.get("exposure") or 0.0)
        if exposure:
            t.mul_(2.0 ** exposure)
        if opts.get("colorspace", "linear_to_srgb") == "linear_to_srgb":
            t.copy_(color.linear_to_srgb(t))
        if opts.get("clamp", True):
            t.clamp_(0.0, 1.0)

    def _embedded_fps(self, path):
        hdr = codecs.read_exr_header(path)
        value = hdr.get("attrs", {}).get("sequenceIO_fps")
        return float(value) if value else None
