# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Bone-Studio Sequence IO — custom nodes de ComfyUI para secuencias de imágenes.

Carga y guarda secuencias PNG / JPG / EXR (hasta 32 bits float) frame a frame en CUALQUIER carpeta
del host (con permiso explícito), como si fueran un vídeo: lote IMAGE + MASK + VIDEO + fps, sin
pasar por un MP4 comprimido. Pensado para VFX / producción audiovisual con modelos de vídeo.

Instalación: copia esta carpeta en ComfyUI/custom_nodes/ e instala `requirements.txt`
(opencv-python, OpenEXR). Reinicia ComfyUI.
"""
import logging

from .sequence_io.nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

WEB_DIRECTORY = "./web"

# Rutas HTTP (explorador de carpetas, permisos, cola). Protegido para no tumbar ComfyUI si falla
# y para poder importar el paquete fuera de ComfyUI (tests).
try:
    from .sequence_io import routes  # noqa: F401  (importar = registrar)
except Exception as exc:  # pragma: no cover
    logging.getLogger("SequenceIO").warning("[SequenceIO] No se pudieron registrar las rutas HTTP: %s", exc)

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
