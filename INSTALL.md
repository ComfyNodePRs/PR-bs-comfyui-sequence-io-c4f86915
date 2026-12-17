# Manual install / Instalación manual — Bone-Studio Sequence IO

**EN**

1. Unzip so that you get `ComfyUI/custom_nodes/bs-comfyui-sequence-io/` (the folder must contain `__init__.py`).
   - ComfyUI Desktop: `custom_nodes` is inside your Desktop base path (e.g. `<Desktop base path>\custom_nodes`).
2. Install the two dependencies with the **Python that runs ComfyUI**:
   - Desktop (Windows): `<Desktop base path>\.venv\Scripts\python.exe -m pip install -r custom_nodes\bs-comfyui-sequence-io\requirements.txt`
   - Portable (Windows): `python_embeded\python.exe -m pip install -r ComfyUI\custom_nodes\bs-comfyui-sequence-io\requirements.txt`
   - Linux / macOS (venv activated): `python -m pip install -r custom_nodes/bs-comfyui-sequence-io/requirements.txt`
3. Restart ComfyUI. The nodes are under **image → sequence** (Load/Save PNG/JPG/EXR Sequence).
4. To read/write outside ComfyUI's `output` folder, open the node's Browse dialog and enable
   *Allow any folder on this host* (see README → Permissions).

**ES**

1. Descomprime de forma que quede `ComfyUI/custom_nodes/bs-comfyui-sequence-io/` (la carpeta debe contener `__init__.py`).
   - ComfyUI Desktop: `custom_nodes` está dentro de la ruta base del Desktop (p. ej. `<ruta base del Desktop>\custom_nodes`).
2. Instala las dos dependencias con el **Python que ejecuta ComfyUI** (comandos arriba).
3. Reinicia ComfyUI. Los nodos están en **image → sequence**.
4. Para leer/escribir fuera de `output`, abre el diálogo Browse del nodo y activa
   *Allow any folder on this host* (ver README → Permissions).

Full documentation: `README.md`. Self-test: `python tests/selftest.py` (with ComfyUI's Python).
