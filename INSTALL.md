# Manual install / Instalación manual — Bone-Studio Sequence IO

**EN**

1. Unzip so that you get `ComfyUI/custom_nodes/bs-comfyui-sequence-io/` (the folder must contain `__init__.py`).
   - ComfyUI Desktop: `custom_nodes` is inside your Desktop base path (e.g. `<Desktop base path>\custom_nodes`).
2. Install the two dependencies with the **Python that runs ComfyUI**:
   - Desktop (Windows): `<Desktop base path>\.venv\Scripts\python.exe -m pip install -r custom_nodes\bs-comfyui-sequence-io\requirements.txt`
   - Portable (Windows): `python_embeded\python.exe -m pip install -r ComfyUI\custom_nodes\bs-comfyui-sequence-io\requirements.txt`
   - Linux / macOS (venv activated): `python -m pip install -r custom_nodes/bs-comfyui-sequence-io/requirements.txt`
3. Restart ComfyUI. The nodes are under **image → sequence** (Load/Save PNG/JPG/EXR Sequence).
4. Type the folder path in the node's `folder` field. To read/write outside ComfyUI's
   `output`/`input`/`temp` folders, create `<ComfyUI user dir>/default/sequence_io/config.json` and
   list those folders in `allowed_roots`, e.g. `{"allowed_roots": ["E:\\projects", "/mnt/renders"]}`
   (or set `"allow_any_path": true`). The change applies on the next run, without restarting
   (see README → Permissions).

**ES**

1. Descomprime de forma que quede `ComfyUI/custom_nodes/bs-comfyui-sequence-io/` (la carpeta debe contener `__init__.py`).
   - ComfyUI Desktop: `custom_nodes` está dentro de la ruta base del Desktop (p. ej. `<ruta base del Desktop>\custom_nodes`).
2. Instala las dos dependencias con el **Python que ejecuta ComfyUI** (comandos arriba).
3. Reinicia ComfyUI. Los nodos están en **image → sequence**.
4. Escribe la ruta de la carpeta en el campo `folder` del nodo. Para leer/escribir fuera de
   `output`/`input`/`temp`, crea `<carpeta user de ComfyUI>/default/sequence_io/config.json` y pon
   esas carpetas en `allowed_roots`, p. ej. `{"allowed_roots": ["E:\\proyectos", "/mnt/renders"]}`
   (o `"allow_any_path": true`). Se aplica en la siguiente ejecución, sin reiniciar
   (ver README → Permissions).

Full documentation: `README.md`. Self-test: `python tests/selftest.py` (with ComfyUI's Python).
