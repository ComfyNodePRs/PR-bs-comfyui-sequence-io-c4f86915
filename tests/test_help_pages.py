# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Every node has its quick help: web/docs/<node>.md, opened by the '?' on its title bar and by ComfyUI's node info panel."""
import os

import _fake

_fake.fresh_env()
nodes = _fake.mod("nodes")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "web", "docs")


def test_every_node_has_a_help_page():
    pages = {f[:-3] for f in os.listdir(DOCS) if f.endswith(".md")}
    missing = set(nodes.NODE_CLASS_MAPPINGS) - pages
    assert not missing, missing
    for name in pages:
        text = open(os.path.join(DOCS, name + ".md"), encoding="utf-8").read()
        assert text.startswith("# ") and "## How to use" in text, name


def test_the_help_script_is_served():
    assert os.path.isfile(os.path.join(ROOT, "web", "bs_help.js"))
