# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Tests de las rutas HTTP (con un servidor aiohttp de pruebas y las rutas reales del paquete)."""
import asyncio
import os
import tempfile

import numpy as np
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import _fake

base = _fake.fresh_env()
config = _fake.mod("config")
codecs = _fake.mod("codecs")
routes = _fake.mod("routes")


def _run(coro):
    return asyncio.run(coro)


async def _client():
    app = web.Application()
    app.add_routes(routes.routes)
    client = TestClient(TestServer(app))
    await client.start_server()
    return client


def _make_seq(folder, n=3, prefix="img_"):
    for i in range(1, n + 1):
        arr = np.full((10, 12, 3), i * 20, dtype=np.uint8)
        codecs.write_bytes_atomic(os.path.join(folder, f"{prefix}{i:04d}.png"), codecs.encode_png(arr))


def test_config_get_and_post():
    config.save({**config.DEFAULTS})

    async def go():
        c = await _client()
        try:
            r = await c.get("/sequence_io/config")
            d = await r.json()
            assert r.status == 200 and d["allow_any_path"] is False and "backend" in d and "output" in d["comfy_dirs"]
            r = await c.post("/sequence_io/config", json={"allow_any_path": True, "allowed_roots": "C:\\x"})
            d = await r.json()
            assert r.status == 200 and d["allow_any_path"] is True and d["allowed_roots"] == ["C:\\x"]
            config.save({**config.DEFAULTS, "lock_permissions": True})
            r = await c.post("/sequence_io/config", json={"allow_any_path": True})
            assert r.status == 403
            r = await c.post("/sequence_io/config", data=b"not json")
            assert r.status == 400
        finally:
            await c.close()
    _run(go())
    config.save({**config.DEFAULTS})


def test_browse_roots_dirs_sequences_and_permissions():
    outside = tempfile.mkdtemp()
    os.makedirs(os.path.join(outside, "sub_b"))
    os.makedirs(os.path.join(outside, "sub_a"))
    os.makedirs(os.path.join(outside, ".hidden"))
    _make_seq(outside, 3)
    config.save({**config.DEFAULTS})

    async def go():
        c = await _client()
        try:
            r = await c.get("/sequence_io/browse")
            d = await r.json()
            assert d["is_root_list"] and {x["kind"] for x in d["roots"]} >= {"output", "input", "temp"}
            r = await c.get("/sequence_io/browse", params={"path": outside})
            assert r.status == 403
            # relativa => dentro de output; ruta de un fichero => su carpeta
            os.makedirs(os.path.join(base, "output", "rel", "sub"), exist_ok=True)
            r = await c.get("/sequence_io/browse", params={"path": "rel"})
            d = await r.json()
            assert r.status == 200 and d["path"] == os.path.join(base, "output", "rel") and d["dirs"][0]["name"] == "sub"
            _make_seq(os.path.join(base, "output", "rel"), 2, "x_")
            r = await c.get("/sequence_io/browse", params={"path": os.path.join(base, "output", "rel", "x_0001.png")})
            d = await r.json()
            assert r.status == 200 and d["path"] == os.path.join(base, "output", "rel") and d["sequences"][0]["count"] == 2
            r = await c.get("/sequence_io/browse", params={"path": os.path.join(outside, "missing")})
            assert r.status in (403, 404)
            config.save({**config.DEFAULTS, "allow_any_path": True})
            r = await c.get("/sequence_io/browse", params={"path": outside, "exts": "png"})
            d = await r.json()
            assert r.status == 200 and [x["name"] for x in d["dirs"]] == ["sub_a", "sub_b"]
            assert d["can_write"] and d["writable"] and d["config"]["allow_any_path"] is True
            s = d["sequences"][0]
            assert s["pattern"] == "img_####.png" and s["count"] == 3 and s["width"] == 12 and s["height"] == 10
            r = await c.get("/sequence_io/thumb", params={"path": s["first_file"], "size": "48"})
            assert r.status == 200 and r.headers["Content-Type"].startswith("image/jpeg")
            r = await c.get("/sequence_io/thumb", params={"path": os.path.join(outside, "nope.png")})
            assert r.status == 404
            r = await c.post("/sequence_io/mkdir", json={"path": outside, "name": "nueva"})
            d = await r.json()
            assert r.status == 200 and os.path.isdir(d["path"])
            r = await c.post("/sequence_io/mkdir", json={"path": outside, "name": "../x"})
            assert r.status == 400
            config.save({**config.DEFAULTS})
            r = await c.get("/sequence_io/thumb", params={"path": s["first_file"]})
            assert r.status == 403
            r = await c.post("/sequence_io/mkdir", json={"path": outside, "name": "otra"})
            assert r.status == 403
            r = await c.get("/sequence_io/jobs")
            assert r.status == 200 and "jobs" in await r.json()
            r = await c.post("/sequence_io/jobs/cancel", json={"id": "nope"})
            assert (await r.json())["ok"] is False
        finally:
            await c.close()
    _run(go())
    config.save({**config.DEFAULTS})
