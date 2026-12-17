# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Helper de tests: inyecta versiones falsas de los módulos de ComfyUI (`folder_paths`, `server`,
`comfy.utils`, `comfy.model_management`, `comfy.cli_args`) para poder importar y ejecutar el
paquete fuera de ComfyUI. Cada `fresh_env()` crea un directorio base temporal nuevo.

Uso:
    import _fake; base = _fake.fresh_env(); pkg = _fake.package()
"""
import importlib
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
PKG_DIR = os.path.dirname(HERE)
PKG_NAME = os.path.basename(PKG_DIR)
PARENT = os.path.dirname(PKG_DIR)

# OpenEXR instalado en una carpeta aparte (variable de entorno SEQUENCE_IO_EXTRA_PYTHONPATH) si no está en el venv.
_extra = os.environ.get("SEQUENCE_IO_EXTRA_PYTHONPATH")
if _extra and _extra not in sys.path:
    sys.path.insert(0, _extra)
if PARENT not in sys.path:
    sys.path.insert(0, PARENT)

_state = {"base": None, "installed": False}


def _point_folder_paths(fp, base):
    fp.get_output_directory = lambda: os.path.join(base, "output")
    fp.get_input_directory = lambda: os.path.join(base, "input")
    fp.get_temp_directory = lambda: os.path.join(base, "temp")
    fp.get_user_directory = lambda: os.path.join(base, "user")


def _install_fakes(base):
    """Crea los módulos falsos UNA sola vez (el paquete los importa y guarda referencias); en las
    llamadas siguientes solo se re-apuntan las carpetas de `folder_paths` al nuevo `base`."""
    if _state["installed"]:
        _point_folder_paths(sys.modules["folder_paths"], base)
        return
    _state["installed"] = True
    fp = types.ModuleType("folder_paths")
    _point_folder_paths(fp, base)
    sys.modules["folder_paths"] = fp

    from aiohttp import web
    srv = types.ModuleType("server")

    class PromptServer:
        instance = None

        def __init__(self):
            self.routes = web.RouteTableDef()
            self.events = []

        def send_sync(self, event, data, sid=None):
            self.events.append((event, data))

    PromptServer.instance = PromptServer()
    srv.PromptServer = PromptServer
    sys.modules["server"] = srv

    comfy = types.ModuleType("comfy")
    utils = types.ModuleType("comfy.utils")

    class ProgressBar:
        def __init__(self, total, node_id=None):
            self.total = total
            self.current = 0

        def update(self, n=1):
            self.current += n
            mm.throw_exception_if_processing_interrupted()

    utils.ProgressBar = ProgressBar
    mm = types.ModuleType("comfy.model_management")

    class InterruptProcessingException(BaseException):
        pass

    mm.InterruptProcessingException = InterruptProcessingException
    mm.interrupted = False

    def throw_exception_if_processing_interrupted():
        if mm.interrupted:
            mm.interrupted = False
            raise InterruptProcessingException()

    mm.throw_exception_if_processing_interrupted = throw_exception_if_processing_interrupted
    cli = types.ModuleType("comfy.cli_args")
    cli.args = types.SimpleNamespace(disable_metadata=False)

    # comfy_api.latest mínimo: VideoComponents / VideoFromComponents (misma forma que ComfyUI)
    import dataclasses
    from fractions import Fraction
    capi = types.ModuleType("comfy_api")
    latest = types.ModuleType("comfy_api.latest")

    @dataclasses.dataclass
    class VideoComponents:
        images: object
        frame_rate: Fraction
        audio: object = None
        metadata: dict = None
        alpha: object = None

    class VideoFromComponents:
        def __init__(self, components, bit_depth=8):
            self._components = components

        def get_components(self):
            return self._components

        def get_frame_rate(self):
            return self._components.frame_rate

    latest.VideoComponents = VideoComponents
    latest.VideoFromComponents = VideoFromComponents
    capi.latest = latest
    sys.modules["comfy_api"] = capi
    sys.modules["comfy_api.latest"] = latest
    comfy.utils = utils
    comfy.model_management = mm
    comfy.cli_args = cli
    sys.modules["comfy"] = comfy
    sys.modules["comfy.utils"] = utils
    sys.modules["comfy.model_management"] = mm
    sys.modules["comfy.cli_args"] = cli


def fresh_env():
    """Nuevo directorio base con output/input/temp/user y módulos falsos apuntando a él."""
    base = tempfile.mkdtemp(prefix="seqio_test_")
    for d in ("output", "input", "temp", "user"):
        os.makedirs(os.path.join(base, d), exist_ok=True)
    _install_fakes(base)
    _state["base"] = base
    # Invalidar la caché de configuración (ruta nueva)
    try:
        cfg = sys.modules.get(f"{PKG_NAME}.sequence_io.config")
        if cfg is not None:
            cfg._cache.update(path=None, mtime=None, data=None)
    except Exception:
        pass
    return base


def package():
    """Importa (una vez) el paquete del nodo y devuelve su módulo raíz."""
    if _state["base"] is None:
        fresh_env()
    return importlib.import_module(PKG_NAME)


def mod(name):
    """Submódulo `sequence_io.<name>` del paquete."""
    package()
    return importlib.import_module(f"{PKG_NAME}.sequence_io.{name}")


def base():
    return _state["base"]


def server_events():
    return sys.modules["server"].PromptServer.instance.events


def set_interrupted():
    sys.modules["comfy.model_management"].interrupted = True
