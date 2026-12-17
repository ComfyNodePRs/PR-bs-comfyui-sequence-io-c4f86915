# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Conversiones de color en torch (CPU, liberan el GIL): sRGB <-> lineal, (des)premultiplicado.

Las transferencias son "espejo" para valores negativos (sign(x) * f(|x|)) y no acotan por arriba,
de modo que los valores HDR > 1 de un EXR sobreviven hasta que el usuario decide `clamp`.
"""
import torch


def srgb_to_linear(x):
    a = x.abs()
    lin = torch.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    return lin.copysign(x) if x.is_floating_point() else lin


def linear_to_srgb(x):
    a = x.abs()
    srgb = torch.where(a <= 0.0031308, a * 12.92, 1.055 * a.clamp_min(1e-12) ** (1.0 / 2.4) - 0.055)
    return srgb.copysign(x)


def premultiply(rgb, alpha):
    """rgb (H,W,3), alpha (H,W) -> rgb * alpha."""
    return rgb * alpha.unsqueeze(-1)


def unpremultiply(rgb, alpha, eps=1e-6):
    a = alpha.unsqueeze(-1)
    return torch.where(a > eps, rgb / a.clamp_min(eps), rgb)


def apply_exposure(x, stops):
    if not stops:
        return x
    return x * (2.0 ** float(stops))
