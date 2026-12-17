# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Registro de nodos: un loader y un saver por formato."""
from .loader import LoadEXRSequence, LoadJPGSequence, LoadPNGSequence
from .saver import SaveEXRSequence, SaveJPGSequence, SavePNGSequence

NODE_CLASS_MAPPINGS = {
    "SequenceIO_LoadPNG": LoadPNGSequence,
    "SequenceIO_LoadJPG": LoadJPGSequence,
    "SequenceIO_LoadEXR": LoadEXRSequence,
    "SequenceIO_SavePNG": SavePNGSequence,
    "SequenceIO_SaveJPG": SaveJPGSequence,
    "SequenceIO_SaveEXR": SaveEXRSequence,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "SequenceIO_LoadPNG": "BS Load PNG Sequence",
    "SequenceIO_LoadJPG": "BS Load JPG Sequence",
    "SequenceIO_LoadEXR": "BS Load EXR Sequence",
    "SequenceIO_SavePNG": "BS Save PNG Sequence",
    "SequenceIO_SaveJPG": "BS Save JPG Sequence",
    "SequenceIO_SaveEXR": "BS Save EXR Sequence",
}
