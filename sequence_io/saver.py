# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Nodos de guardado de secuencias (PNG / JPG / EXR) frame a frame en cualquier carpeta permitida.

Eficiencia:
  - Cada frame se convierte y codifica de forma independiente en un pool de hilos (OpenCV /
    OpenEXR liberan el GIL); nunca se convierte el lote completo a uint8/float16 de golpe.
  - Escritura atómica (`.tmp` + rename): ningún watcher / pipeline ve frames a medias.
  - `write_mode = background`: el nodo encola el trabajo y devuelve el control al instante; el
    frontend recibe el progreso por websocket. `blocking` integra la barra de progreso de ComfyUI
    y respeta el botón "Cancelar".
"""
import datetime as _dt
import json
import logging
import os
import uuid

import numpy as np
import torch
import torch.nn.functional as F

from . import codecs, color, common, jobs, paths, sequence

log = logging.getLogger("SequenceIO")

CATEGORY = "image/sequence"
PREVIEW_MAX_SIDE = 1024

_ALPHA_CHOICES = ["auto", "none", "mask", "mask_inverted"]
_ALPHA_TOOLTIP = ("auto = use the image's own alpha if it has 4 channels, else the 'mask' input if connected, else none. "
                  "mask / mask_inverted = take the alpha from the optional 'mask' input.")


class SequenceSaverBase:
    FORMAT = "png"
    EXT = "png"
    CATEGORY = CATEGORY
    FUNCTION = "save"
    OUTPUT_NODE = True
    RETURN_TYPES = ("STRING", "INT")
    RETURN_NAMES = ("folder", "frame_count")
    SUPPORTS_ALPHA = True
    DESCRIPTION = "Saves an IMAGE batch as a numbered image sequence in any folder of the ComfyUI host."

    @classmethod
    def format_inputs(cls):
        return {}

    @classmethod
    def INPUT_TYPES(cls):
        req = {
            "images": ("IMAGE", {"tooltip": "Batch of frames to write (one file per frame)."}),
            "folder": ("STRING", {"default": "", "tooltip": "Destination folder on the ComfyUI host (Browse button). Empty = ComfyUI output. Relative = subfolder of output."}),
            "filename": ("STRING", {"default": "frame_####", "tooltip": "Name template; the run of # is the zero-padded frame number (render.####  ->  render.0001.ext). May include a subfolder."}),
            "start_number": ("INT", {"default": 1, "min": 0, "max": 100_000_000, "tooltip": "Frame number of the first image (VFX usually 1001)."}),
            "fps": ("FLOAT", {"default": 24.0, "min": 0.0, "max": 1000.0, "step": 0.001, "tooltip": "Frame rate stored in the metadata / sidecar so loaders can recover it."}),
            "existing_files": (["overwrite", "skip", "error"], {"default": "overwrite", "tooltip": "What to do if a target file already exists."}),
            "write_mode": (["blocking", "background"], {"default": "blocking", "tooltip": "blocking = write now with progress bar (cancellable). background = queue the write and return immediately; progress shown as notifications."}),
            "preview": (["first_frame", "none", "all_frames"], {"default": "first_frame", "tooltip": "Preview shown in the node (temp JPEGs, does not touch the destination)."}),
            "write_sidecar": ("BOOLEAN", {"default": False, "tooltip": "Also write <prefix>sequence.json (fps, range, size, colorspace) next to the frames."}),
        }
        req.update(cls.format_inputs())
        spec = {"required": req, "hidden": {"prompt": "PROMPT", "extra_pnginfo": "EXTRA_PNGINFO", "unique_id": "UNIQUE_ID"}}
        if cls.SUPPORTS_ALPHA:
            spec["optional"] = {"mask": ("MASK", {"tooltip": "Optional alpha source (see 'alpha')."})}
        return spec

    # ---------------------------------------------------------------------------------------
    # Caché: re-ejecutar si falta alguno de los ficheros de destino
    # ---------------------------------------------------------------------------------------
    @classmethod
    def _targets(cls, folder, filename, start_number, count):
        folder_abs = paths.resolve_folder(folder, "write")
        template = str(filename or "").strip().replace("\\", "/")
        sub, base = os.path.split(template)
        if sub:
            folder_abs = paths.check_allowed(os.path.join(folder_abs, sub), "write")
        names = [sequence.build_filename(base, int(start_number) + i, cls.EXT) for i in range(count)]
        return folder_abs, base, [os.path.join(folder_abs, n) for n in names]

    @classmethod
    def IS_CHANGED(cls, images=None, folder="", filename="frame_####", start_number=1, **kwargs):
        """ComfyUI omite un nodo cuya entrada no cambió. Aquí además se tiene en cuenta si los
        ficheros de destino EXISTEN: borra unos frames y vuelve a ejecutar, y se reescriben."""
        try:
            count = int(images.shape[0]) if images is not None else 0
            _, _, targets = cls._targets(folder, filename, start_number, count)
            missing = sum(1 for p in targets if not os.path.exists(p))
            return f"{len(targets)}:{missing}"
        except Exception:
            return float("nan")

    # ---------------------------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------------------------
    @staticmethod
    def _alpha_source(images, mask, mode):
        """Devuelve callable(i) -> alpha (H,W) float en [0..1], o None si no hay alpha."""
        n, h, w, c = images.shape
        if mode == "none":
            return None
        if mode == "auto":
            if c >= 4:
                return lambda i: images[i, :, :, 3]
            if mask is None:
                return None
            mode = "mask"
        if mask is None:
            raise ValueError(f"alpha = '{mode}' requiere conectar la entrada opcional 'mask'.")
        m = mask.detach()
        if m.device.type != "cpu":
            m = m.cpu()
        if m.ndim == 2:
            m = m[None]
        elif m.ndim == 4:  # (N,H,W,C) o (N,C,H,W): nos quedamos con el primer canal
            m = m[..., 0] if m.shape[-1] in (1, 3, 4) else m[:, 0]
        m = m.float()
        if m.shape[-2:] != (h, w):
            m = F.interpolate(m[:, None], size=(h, w), mode="bilinear", align_corners=False)[:, 0]
        if m.shape[0] not in (1, n):
            raise ValueError(f"La máscara tiene {m.shape[0]} frames y las imágenes {n}: deben coincidir (o ser 1).")
        inverted = mode == "mask_inverted"

        def fn(i):
            a = m[i if m.shape[0] == n else 0]
            return (1.0 - a) if inverted else a
        return fn

    @staticmethod
    def _to_uint(t, bits):
        """Tensor float (H,W,C) [0..1] -> numpy uint8 / uint16 (H,W,C)."""
        t = t.clamp(0.0, 1.0)
        if bits == 16:
            t.mul_(65535.0).add_(0.5)
            return t.to(torch.int32).numpy().astype(np.uint16)
        t.mul_(255.0).add_(0.5)
        return t.to(torch.uint8).numpy()

    def _write_previews(self, images, preview, unique_id):
        if preview == "none":
            return []
        n = images.shape[0]
        idx = [0] if preview == "first_frame" else list(range(n))
        tdir = common.temp_dir()
        tag = f"seqio_{unique_id or 'x'}_{uuid.uuid4().hex[:8]}"
        results = [None] * len(idx)

        def make(k, i):
            def run():
                u8 = self._to_uint(images[i, :, :, :3].clone(), 8)
                u8 = codecs.resize_max(u8, PREVIEW_MAX_SIDE)
                name = f"{tag}_{i:05d}.jpg"
                codecs.write_bytes_atomic(os.path.join(tdir, name), codecs.encode_jpg(u8, quality=85))
                results[k] = {"filename": name, "subfolder": "sequence_io", "type": "temp"}
            return run

        common.run_parallel([make(k, i) for k, i in enumerate(idx)])
        return [r for r in results if r]

    def _frame_writer(self, images, alpha_fn, meta, opts):
        """-> callable(i, path) que escribe el frame i en `path`. Implementado por cada formato."""
        raise NotImplementedError

    def _sidecar(self, folder, template, start_number, n, w, h, fps, has_alpha, opts):
        prefix, padding, suffix, _ = sequence.parse_template(template)
        data = {
            "generator": "ComfyUI Sequence IO", "format": self.FORMAT, "pattern": f"{prefix}{'#' * padding}{suffix}.{self.EXT}",
            "first": int(start_number), "last": int(start_number) + n - 1, "count": n, "fps": float(fps),
            "width": int(w), "height": int(h), "alpha": bool(has_alpha),
            "created": _dt.datetime.now().isoformat(timespec="seconds"),
            "options": {k: v for k, v in opts.items() if isinstance(v, (int, float, str, bool))},
        }
        path = common.sidecar_path(folder, prefix)
        codecs.write_bytes_atomic(path, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
        return path

    # ---------------------------------------------------------------------------------------
    # Ejecución
    # ---------------------------------------------------------------------------------------
    def save(self, images, folder, filename, start_number, fps, existing_files, write_mode, preview, write_sidecar,
             mask=None, prompt=None, extra_pnginfo=None, unique_id=None, **opts):
        images = images.detach()
        if images.device.type != "cpu":
            images = images.cpu()
        if images.ndim != 4:
            raise ValueError(f"'images' debe ser un lote (N,H,W,C); recibido shape {tuple(images.shape)}")
        n, h, w, c = images.shape

        folder_abs, base, targets = self._targets(folder, filename, start_number, n)
        os.makedirs(folder_abs, exist_ok=True)
        numbers = [int(start_number) + i for i in range(n)]
        existing = [p for p in targets if os.path.exists(p)]
        skip = set()
        if existing:
            if existing_files == "error":
                raise FileExistsError(f"Ya existen {len(existing)} fichero(s) en {folder_abs} (p. ej. {os.path.basename(existing[0])}). "
                                      "Cambia existing_files a overwrite / skip o usa otro nombre/carpeta.")
            if existing_files == "skip":
                skip = {i for i, p in enumerate(targets) if os.path.exists(p)}

        alpha_fn = self._alpha_source(images, mask, opts.get("alpha", "none")) if self.SUPPORTS_ALPHA else None
        meta = {
            "fps": float(fps), "numbers": numbers, "count": n,
            "prompt": None if (prompt is None or common.metadata_disabled()) else json.dumps(prompt),
            "extra": None if (extra_pnginfo is None or common.metadata_disabled()) else {k: json.dumps(v) for k, v in extra_pnginfo.items()},
        }
        writer = self._frame_writer(images, alpha_fn, meta, opts)

        ui_images = self._write_previews(images, preview, unique_id)
        if write_sidecar:
            self._sidecar(folder_abs, base, start_number, n, w, h, fps, alpha_fn is not None, opts)

        todo = [i for i in range(n) if i not in skip]
        prefix, padding, suffix, _ = sequence.parse_template(base)
        pattern = f"{prefix}{'#' * padding}{suffix}.{self.EXT}"
        info = {"folder": folder_abs, "pattern": pattern, "count": len(todo), "skipped": len(skip),
                "first": numbers[0], "last": numbers[-1], "format": self.FORMAT, "job": None}

        def make_task(i):
            return lambda: writer(i, targets[i])

        if write_mode == "background":
            job = jobs.Job("save", f"{self.FORMAT.upper()} {pattern} ({len(todo)} frames)", len(todo), folder_abs)

            # `writer` (vía make_task) mantiene viva la referencia al lote solo mientras el trabajo
            # está en cola / en curso; al terminar, la cola suelta `run` y con ella el lote.
            def run(job):
                job.done = common.run_parallel([make_task(i) for i in todo], on_done=lambda k: job.progress(),
                                               cancel_check=lambda: job.cancelled)
            jobs.manager.submit(job, run)
            info["job"] = job.id
            log.info("[SequenceIO] Encolado: %s -> %s (%d frames)", pattern, folder_abs, len(todo))
        else:
            pbar = common.progress_bar(max(1, len(todo)))
            common.run_parallel([make_task(i) for i in todo], on_done=lambda k: pbar.update(1))
            log.info("[SequenceIO] Guardados %d frames %s en %s (%d omitidos)", len(todo), pattern, folder_abs, len(skip))

        return {"ui": {"images": ui_images, "sequence_io": [info]}, "result": (folder_abs, n)}


# ==============================================================================================
# PNG
# ==============================================================================================
class SavePNGSequence(SequenceSaverBase):
    FORMAT = "png"
    EXT = "png"
    DESCRIPTION = "Saves a PNG sequence: 8 or 16 bits per channel, with or without alpha, optional embedded workflow."

    @classmethod
    def format_inputs(cls):
        return {
            "bit_depth": (["8", "16"], {"default": "8", "tooltip": "Bits per channel. 16 preserves more precision (larger files)."}),
            "alpha": (_ALPHA_CHOICES, {"default": "auto", "tooltip": _ALPHA_TOOLTIP}),
            "compression": ("INT", {"default": 4, "min": 0, "max": 9, "tooltip": "zlib level: 0 = fastest/largest, 9 = smallest/slowest."}),
            "embed_workflow": ("BOOLEAN", {"default": True, "tooltip": "Embed the workflow/prompt JSON in every PNG (like ComfyUI's Save Image)."}),
        }

    def _frame_writer(self, images, alpha_fn, meta, opts):
        bits = 16 if str(opts.get("bit_depth", "8")) == "16" else 8
        compression = int(opts.get("compression", 4))
        embed = bool(opts.get("embed_workflow", True))
        fps = meta["fps"]
        numbers = meta["numbers"]

        def write(i, path):
            frame = images[i, :, :, :3]
            a = alpha_fn(i) if alpha_fn else None
            t = torch.cat([frame, a.unsqueeze(-1)], dim=-1) if a is not None else frame.clone()
            arr = self._to_uint(t, bits)
            texts = {"sequence_io": json.dumps({"fps": fps, "frame": numbers[i], "index": i, "count": meta["count"]})}
            if embed:
                if meta["prompt"]:
                    texts["prompt"] = meta["prompt"]
                if meta["extra"]:
                    texts.update(meta["extra"])
            codecs.write_bytes_atomic(path, codecs.encode_png(arr, compression, texts))
        return write


# ==============================================================================================
# JPG
# ==============================================================================================
class SaveJPGSequence(SequenceSaverBase):
    FORMAT = "jpg"
    EXT = "jpg"
    SUPPORTS_ALPHA = False
    DESCRIPTION = "Saves a JPEG sequence (quality, chroma subsampling, progressive). JPEG has no alpha."

    @classmethod
    def format_inputs(cls):
        return {
            "quality": ("INT", {"default": 95, "min": 1, "max": 100, "tooltip": "JPEG quality (95+ for review/VFX proxies)."}),
            "chroma_subsampling": (["4:4:4", "4:2:2", "4:2:0"], {"default": "4:4:4", "tooltip": "4:4:4 keeps full colour resolution; 4:2:0 is smallest."}),
            "progressive": ("BOOLEAN", {"default": False}),
            "optimize": ("BOOLEAN", {"default": False, "tooltip": "Optimised Huffman tables (slightly smaller, slower)."}),
        }

    def _frame_writer(self, images, alpha_fn, meta, opts):
        quality = int(opts.get("quality", 95))
        subsampling = opts.get("chroma_subsampling", "4:4:4")
        progressive = bool(opts.get("progressive", False))
        optimize = bool(opts.get("optimize", False))

        def write(i, path):
            arr = self._to_uint(images[i, :, :, :3].clone(), 8)
            codecs.write_bytes_atomic(path, codecs.encode_jpg(arr, quality, subsampling, progressive, optimize))
        return write


# ==============================================================================================
# EXR
# ==============================================================================================
class SaveEXRSequence(SequenceSaverBase):
    FORMAT = "exr"
    EXT = "exr"
    DESCRIPTION = "Saves an OpenEXR sequence: 16-bit half or 32-bit float, all OpenEXR compressions, sRGB->linear, alpha/premultiply."

    @classmethod
    def format_inputs(cls):
        return {
            "pixel_type": (["half", "float"], {"default": "half", "tooltip": "half = 16-bit float (standard for colour). float = 32-bit float (data / maximum precision)."}),
            "compression": (codecs.EXR_COMPRESSIONS, {"default": "zip", "tooltip": "Lossless: none, rle, zips, zip, piz. Lossy: pxr24 (float->24 bit), b44/b44a (half only), dwaa/dwab (see dwa_compression_level)."}),
            "dwa_compression_level": ("FLOAT", {"default": 45.0, "min": 0.0, "max": 500.0, "step": 1.0, "tooltip": "Only for dwaa/dwab. Lower = better quality / larger files (45 is the OpenEXR default)."}),
            "colorspace": (["srgb_to_linear", "none"], {"default": "srgb_to_linear", "tooltip": "ComfyUI images are sRGB; EXR is expected to be linear. 'none' writes the values as-is."}),
            "alpha": (_ALPHA_CHOICES, {"default": "auto", "tooltip": _ALPHA_TOOLTIP}),
            "alpha_mode": (["straight", "premultiply"], {"default": "straight", "tooltip": "EXR convention is premultiplied alpha; 'premultiply' multiplies RGB by alpha before writing."}),
        }

    def _frame_writer(self, images, alpha_fn, meta, opts):
        pixel_type = opts.get("pixel_type", "half")
        compression = opts.get("compression", "zip")
        dwa_level = float(opts.get("dwa_compression_level", 45.0))
        to_linear = opts.get("colorspace", "srgb_to_linear") == "srgb_to_linear"
        premult = opts.get("alpha_mode", "straight") == "premultiply"
        fps = meta["fps"]
        numbers = meta["numbers"]

        def write(i, path):
            rgb = images[i, :, :, :3].float()
            if to_linear:
                rgb = color.srgb_to_linear(rgb)
            a = alpha_fn(i) if alpha_fn else None
            if a is not None:
                a = a.clamp(0.0, 1.0).contiguous()
                if premult:
                    rgb = color.premultiply(rgb, a)
            attrs = {"sequenceIO_fps": float(fps), "sequenceIO_frame": int(numbers[i]),
                     "sequenceIO_colorspace": "linear" if to_linear else "srgb-as-is",
                     "comments": "ComfyUI Sequence IO"}
            codecs.write_exr(path, rgb.contiguous().numpy(), a.numpy() if a is not None else None,
                             pixel_type, compression, dwa_level, attrs)
        return write
