# Bone-Studio Sequence IO — for ComfyUI

> **EN** · Load and save **image sequences** (PNG 8/16-bit · JPG · OpenEXR half/float) from and to
> **any folder of the ComfyUI host**, as if they were videos: an IMAGE batch + MASK + VIDEO + fps,
> with **no MP4 compression in between**. Automatic sequence detection, an explicit list of allowed
> host folders in `config.json`, parallel disk I/O and background writes.
> Built for VFX / audiovisual pipelines that feed video models.
>
> **ES** · Carga y guarda **secuencias de imágenes** (PNG 8/16 bits · JPG · OpenEXR half/float)
> desde y hacia **cualquier carpeta del host de ComfyUI**, como si fueran vídeos: lote IMAGE + MASK +
> VIDEO + fps, **sin pasar por un MP4 comprimido**. Detección automática de secuencias, lista
> explícita de carpetas del host permitidas en `config.json`, E/S en paralelo y escritura en segundo plano. Pensado
> para VFX / producción audiovisual con modelos de vídeo. *(Guía rápida en español al final.)*

![License: GPL v3](https://img.shields.io/badge/License-GPLv3-AC1F23.svg)
&nbsp;·&nbsp; Bilingual EN/ES &nbsp;·&nbsp; Python 3.10–3.13 &nbsp;·&nbsp; Windows / Linux / macOS hosts &nbsp;·&nbsp; works with ComfyUI 0.25 to 0.48; the `VIDEO` output needs a ComfyUI with `comfy_api` (2025+), everything else works on older versions too

---

## Contents

- [Why](#why)
- [Install](#install)
- [Nodes](#nodes)
  - [Load PNG / JPG / EXR Sequence](#load-png--jpg--exr-sequence)
  - [Save PNG / JPG / EXR Sequence](#save-png--jpg--exr-sequence)
- [Permissions: working outside `output`](#permissions-working-outside-output)
- [Frame numbering, patterns and templates](#frame-numbering-patterns-and-templates)
- [fps and metadata](#fps-and-metadata)
- [Performance and memory](#performance-and-memory)
- [Background writes](#background-writes)
- [Formats in detail](#formats-in-detail)
- [Cross-platform notes](#cross-platform-notes)
- [Configuration reference](#configuration-reference)
- [Troubleshooting](#troubleshooting)
- [Development and tests](#development-and-tests)
- [Guía rápida (ES)](#guía-rápida-es)

---

## Why

Video models produce batches of frames. Saving them as an MP4 loses precision, colour range and
alpha; loading an MP4 back means decoding a lossy codec again. Studios work with **numbered image
sequences** (`shot010.1001.exr`, `frame_0001.png`, …) on shared drives, in linear EXR, with alpha
and with a known frame rate. This package makes ComfyUI speak that language:

- **One node per format** for loading and for saving, each with the options that matter for that
  format (bit depth, alpha, EXR pixel type / compression / colour space, JPEG quality…).
- **Any folder of the host** (the machine running ComfyUI), not just `output` — after you allow it.
- **Automatic sequence detection**: type a folder (or paste the path of one frame) and the loader
  finds the sequence, its padding and its frame range.
- **Video semantics**: a loaded sequence is an IMAGE batch plus a `VIDEO` output (with fps) that
  plugs straight into ComfyUI's *Save Video* / *Create Video* nodes.
- **Efficient**: one pre-allocated tensor, parallel decode/encode that releases the GIL, atomic file
  writes, cache-aware re-execution, a RAM guard, and a background write queue so long saves never
  block the graph.

## Install

**ComfyUI-Manager or the Comfy Registry:** search for **Bone-Studio Sequence IO** (publisher `bonestudio`,
id `bs-comfyui-sequence-io`), install and restart ComfyUI. The Manager installs the two dependencies of
`requirements.txt` for you. With comfy-cli: `comfy node install bs-comfyui-sequence-io`.

**By hand:**

1. Clone the repository into `ComfyUI/custom_nodes/`
   (`git clone https://github.com/juangea/bs-comfyui-sequence-io`), so that you get:
   ```
   ComfyUI/custom_nodes/bs-comfyui-sequence-io/
   ```
2. Install the two extra dependencies **with the Python that runs ComfyUI** (ComfyUI-Manager does
   this automatically from `requirements.txt`):
   ```bash
   python -m pip install -r custom_nodes/bs-comfyui-sequence-io/requirements.txt
   ```
   - `opencv-python` — fast PNG (8/16-bit) and JPEG encoding/decoding.
   - `OpenEXR` (3.2+) — EXR half/float, every OpenEXR compression, layers, header attributes.
   Pillow is used as a fallback for 8-bit PNG/JPG if OpenCV is missing (16-bit PNG then needs OpenCV).
3. Restart ComfyUI. The nodes appear under **image → sequence**.

ComfyUI Desktop: the `custom_nodes` folder is inside your Desktop base path (e.g. `<Desktop base path>\custom_nodes`)
and the Python is the one in `.venv` of that base path.

## Nodes

All six nodes share the same `folder` field, where you type or paste a path of the host. Folders
outside ComfyUI's own ones must be allowed first (see
[Permissions](#permissions-working-outside-output)). `folder` accepts:

- an absolute path of the host (`E:\renders\shot010\exr`, `/mnt/renders/shot010/exr`, `~/renders`);
- a relative path, resolved inside ComfyUI's `output` (savers) or `input`/`output` (loaders);
- nothing (savers write to ComfyUI `output`);
- **the path of one frame** (loaders): the folder and the sequence pattern are deduced from it —
  handy when you paste a path from your file manager.

### Load PNG / JPG / EXR Sequence

Outputs: `images` (IMAGE, N×H×W×3 float 0..1) · `mask` (MASK, N×H×W) · `video` (VIDEO, when your
ComfyUI has the video API) · `frame_count` (INT) · `fps` (FLOAT) · `folder` (STRING, absolute).

| Input | Meaning |
|---|---|
| `folder` | Folder (or one frame) on the host. |
| `pattern` | `*` = auto-detect (the longest sequence in the folder). A glob (`beauty_*.exr`) or a template with `#` (`beauty.####.exr`) selects one sequence explicitly. Case-insensitive on every OS. |
| `frame_range` | Frame **numbers** to load: `1001-1100`, `1001-`, `-1100`. Empty = all. |
| `skip_first_frames` / `frame_count` / `frame_step` | Slice the selection: skip N, keep at most N (0 = all), take every Nth. Use these to work in chunks on long sequences. |
| `fps` | Frame rate reported on the `fps`/`video` outputs. `0` = read it from the sequence metadata (sidecar JSON → PNG text chunk → EXR attribute), else 24. |
| `missing_frames` | Gaps in the numbering: `error` (default), `skip`, or `hold_previous` (repeat the previous frame, like a hold in an editor). |
| `mask_output` | `alpha`: mask = alpha channel (opaque = 1). `inverted_alpha`: `1 - alpha`, the convention of ComfyUI's *Load Image*. Files without alpha give a small placeholder mask instead of a full-size one (saves RAM). |

EXR loader extras:

| Input | Meaning |
|---|---|
| `layer` | EXR layer to read (`diffuse`, `specular`…). Empty = base `RGB`/`RGBA` (falls back to `Y`/`Z` for single-channel files). |
| `colorspace` | `linear_to_srgb` (default; ComfyUI images are display-referred) or `none`. |
| `exposure` | Stops applied before the colour conversion (`+1` = twice as bright). |
| `clamp` | Clamp to 0..1 after conversion (recommended for models). Off keeps HDR values > 1. |
| `alpha_mode` | `straight` or `unpremultiply` (EXR alpha is normally premultiplied). |

Mixed resolutions in one sequence raise a clear error naming the offending frame. Greyscale files
are expanded to RGB. `dataWindow` ≠ `displayWindow` EXRs are placed correctly inside the display window.

### Save PNG / JPG / EXR Sequence

Outputs: `folder` (absolute path written) · `frame_count`. They are output nodes and show a preview.

| Input | Meaning |
|---|---|
| `images` | The batch; one file per frame. |
| `folder` | Destination on the host. Empty = ComfyUI `output`. Relative = subfolder of `output`. |
| `filename` | Name template. The run of `#` is the zero-padded frame number: `shot010.####` → `shot010.1001.exr`. Without `#`, `_####` is appended. May contain a subfolder (`v003/shot010.####`). |
| `start_number` | Number of the first frame (VFX convention: 1001). |
| `fps` | Stored in the metadata / sidecar so loaders can recover it (`fps = 0`). Link it from a loader's `fps` output to keep it through a round trip. |
| `existing_files` | `overwrite` · `skip` (keep existing frames, write only the missing ones) · `error`. |
| `write_mode` | `blocking` (progress bar, cancellable with ComfyUI's Cancel) or `background` (see [Background writes](#background-writes)). |
| `preview` | `first_frame` · `none` · `all_frames` (thumbnails in temp, never touches the destination). |
| `write_sidecar` | Also write `<prefix>sequence.json` with fps, range, size, colour space. |
| `mask` (optional) | Alpha source, see `alpha`. Resized to the images if needed; 1 mask is broadcast to all frames. |

Format-specific:

| Node | Inputs |
|---|---|
| **PNG** | `bit_depth` 8/16 · `alpha` (`auto` = image's 4th channel, else the `mask` input if connected, else none · `none` · `mask` · `mask_inverted`) · `compression` 0–9 (zlib; 4 by default, 1 is much faster with ~10 % larger files) · `embed_workflow` (prompt + workflow JSON in every PNG, like *Save Image*). |
| **JPG** | `quality` 1–100 · `chroma_subsampling` 4:4:4 / 4:2:2 / 4:2:0 · `progressive` · `optimize`. No alpha (JPEG has none). |
| **EXR** | `pixel_type` `half` (16-bit float) / `float` (32-bit float) · `compression` none, rle, zips, zip, piz, pxr24, b44, b44a, dwaa, dwab (+ htj2k32, htj2k256 with OpenEXR ≥ 3.4) · `dwa_compression_level` · `colorspace` `srgb_to_linear` (default) / `none` · `alpha` (as PNG) · `alpha_mode` `straight` / `premultiply`. |

The node draws a one-line summary of the last run under its widgets (`120 × shot010.####.exr` and the folder).

## Permissions: working outside `output`

By default the nodes can only **read** from ComfyUI's `output`, `input` and `temp` folders and
**write** to `output` — the same trust model as the built-in nodes. To use any other folder of the
host you allow it explicitly in a small JSON file on the server:

```
<ComfyUI user dir>/default/sequence_io/config.json
```

The ComfyUI user dir is the `user` folder of your ComfyUI install (or the one set with
`--user-directory`). Create the `sequence_io` folder and the file if they do not exist, for example:

```json
{
  "allowed_roots": ["E:\\projects", "F:\\renders"]
}
```

or, on Linux / macOS, `{"allowed_roots": ["/mnt/projects", "/mnt/renders"]}`.

- **`allowed_roots`** — a list of folders allowed for reading and writing (with all their
  subfolders) while everything else stays locked. The recommended way, also on a shared render server.
- **`allow_any_path: true`** — read and write anywhere the ComfyUI process can.

The file is read again whenever it changes, so the next run uses the new setting without restarting
ComfyUI. Paths are normalised and compared through their real path, so `..` or symlinks/junctions
cannot escape the allowed roots. A denied folder is reported before execution (loaders, at
validation) or as a clear execution error (savers) naming the folder.

> ⚠ With `allow_any_path` on, anyone who can reach your ComfyUI UI can read and write any folder
> the ComfyUI process can. Prefer `allowed_roots` on servers exposed to other people.

## Frame numbering, patterns and templates

A **sequence** is a set of files in one folder that share prefix, suffix, extension and zero-padding
and differ only in the **last** group of digits of the name:

```
beauty.1001.exr   beauty.1002.exr   …      → pattern  beauty.####.exr
frame_0001.png    frame_0002.png    …      → pattern  frame_####.png
render_v002_0001_alpha.png …               → pattern  render_v002_####_alpha.png
```

Padding is inferred: same digit count everywhere (`1001…1100` or `0001…0100`) → that many `#`;
zero-led numbers that overflow (`0999, 1000`) → the padded width; plain unpadded counting
(`1, 2, …, 120`) → `#`. Files without a number form an "unnumbered" sequence in natural order.

Saver templates use the same `#` rule. `shot010.####` + `start_number 1001` writes
`shot010.1001.ext`, `shot010.1002.ext`, …

## fps and metadata

- Savers store the fps in every file they can: a `sequence_io` text chunk in PNG (`{"fps": 25,
  "frame": 1001, …}`), custom attributes in EXR (`sequenceIO_fps`, `sequenceIO_frame`,
  `sequenceIO_colorspace`) and, optionally, a `<prefix>sequence.json` sidecar for every format
  (the only way for JPG).
- Loaders with `fps = 0` recover it from the sidecar, then from the first file's metadata, else 24.
- PNG savers also embed the ComfyUI prompt and workflow (like *Save Image*); drag a frame into
  ComfyUI to reload the workflow. Disable with `embed_workflow` or ComfyUI's `--disable-metadata`.

## Performance and memory

- **Memory** is dominated by ComfyUI's own IMAGE format: N × H × W × 3 × 4 bytes
  (1000 frames of 1920×1080 = **24.9 GB**, plus 8.3 GB if there is alpha). The loader allocates that
  tensor **once** and decodes straight into it — no list of frames, no `torch.stack` copy. A RAM
  guard aborts with a clear message (and the numbers) when the batch would not fit in the free RAM;
  use `frame_count` / `frame_step` / `frame_range` to work in chunks, or set `memory_guard: false`.
- **Disk / CPU**: frames are decoded and encoded in a thread pool (`io_threads`, default
  `min(8, CPUs)`). OpenCV, OpenEXR and torch release the GIL, so throughput scales with cores and
  disk (≈6× with 8 threads on the reference machine: 1080p PNG in ~30 ms, JPG in ~5 ms, EXR half
  ZIP in ~25 ms per frame). Savers convert **one frame at a time** — the batch is never duplicated
  in uint8/half. Files are written atomically (`.tmp` + rename), so watchers never see half frames.
- **Caching**: loaders hash the names, sizes and mtimes of the selected files. Re-queueing with an
  unchanged folder reuses ComfyUI's cache and reads nothing.
- **Never blocks the graph**: long saves can go to the background queue. ComfyUI's *Cancel*
  interrupts a blocking save/load between frames.
- Sequences are scanned with `os.scandir` (thousands of files in milliseconds, also on network shares).

## Background writes

`write_mode = background` validates and prepares the job, queues it and returns immediately, so the
rest of the graph continues (or the next prompt starts). A single writer thread processes jobs in
order, each with its own thread pool. The queue holds at most 4 jobs; a 5th blocks until a slot is
free, so RAM cannot pile up. Progress and results appear as ComfyUI notifications and in a small
panel at the bottom-right. The node's
preview and summary are produced immediately from the tensor. The batch tensor stays referenced only
until its job finishes. Jobs run on a daemon thread: if ComfyUI is shut down mid-job the pending
frames are lost (finished ones are complete files).

## Formats in detail

| | Read | Write |
|---|---|---|
| **PNG** | 8/16-bit, grey / grey+alpha / RGB / RGBA, palette. 16-bit → float with 1/65535 precision. | 8 or 16 bits, RGB or RGBA, zlib 0–9, text chunks (fps, prompt, workflow). |
| **JPG** | Baseline / progressive, grey / RGB, EXIF orientation ignored (renders are never rotated). | Quality, chroma subsampling, progressive, optimised Huffman. |
| **EXR** | Scanline & tiled, half / float / uint channels, RGB(A) grouped or named layers, `dataWindow` handling, NaN/Inf cleaned. | Scanline, half or float, RGB or RGBA, all compressions (`dwa*` level), custom attributes. Lossless: none/rle/zips/zip/piz. Lossy: pxr24 (float only), b44/b44a (half only), dwaa/dwab. |

Colour: ComfyUI images are sRGB-encoded 0..1. EXR savers convert sRGB → linear by default
(`colorspace`), loaders convert linear → sRGB; both use the exact piecewise sRGB curve, mirrored
for negative values, without clamping until you ask for it.

## Cross-platform notes

- The **host** decides everything: all path handling (`os.path`, drives, mount points, case
  sensitivity) runs on the server, so the paths you type in `folder` are paths of the machine
  running ComfyUI, also when you open the UI from another computer.
- Windows: drive letters (`E:\`) and UNC paths (`\\server\share\…`, also with forward slashes),
  junctions resolved, case-insensitive matching, `os.replace` atomic rename, Unicode paths (files are
  read/written through `numpy.fromfile`/`open`, never through OpenCV's ANSI-only path API).
- Linux: case-sensitive paths, case-insensitive globs.
- macOS: path comparisons are case-insensitive like the default APFS/HFS+.
- The config file lives in ComfyUI's user directory on every OS.

Background jobs report their progress to the UI through the websocket event `sequence_io.job`
`{id, status, done, total, folder, description, error}`.

## Configuration reference

`<ComfyUI user dir>/default/sequence_io/config.json`, written by hand (every key is optional; a
missing key keeps its default):

```json
{
  "allow_any_path": false,
  "allowed_roots": [],
  "io_threads": 0,
  "memory_guard": true
}
```

| Key | Default | Meaning |
|---|---|---|
| `allow_any_path` | `false` | Read/write anywhere the ComfyUI process can. |
| `allowed_roots` | `[]` | Extra folders allowed for read **and** write. |
| `io_threads` | `0` (auto = min(8, CPUs)) | Worker threads for decode/encode. |
| `memory_guard` | `true` | Abort loads that do not fit in free RAM. |

Changes are picked up on the next run, without restarting ComfyUI.

## Troubleshooting

- **"Para leer/escribir EXR instala OpenEXR"** — `pip install OpenEXR` with ComfyUI's Python
  (the package ships wheels for Windows, Linux and macOS, Python 3.8+).
- **"no está permitido leer/escribir …"** — add the folder to `allowed_roots` (or set
  `allow_any_path: true`) in `config.json`; the next run picks it up without restarting ComfyUI.
  See [Permissions](#permissions-working-outside-output).
- **"Faltan N frame(s)"** — the numbering has gaps; choose `missing_frames = skip` or `hold_previous`.
- **"necesita X GB en RAM"** — load fewer frames (`frame_count`, `frame_step`, `frame_range`).
- **Several sequences in one folder** — the longest is used; pick one with `pattern`
  (`beauty.####.exr` or `beauty_*.exr`), or paste the path of one of its frames in `folder`.
- **16-bit PNG looks 8-bit in Pillow-based tools** — Pillow downgrades 16-bit RGB(A) PNGs on read;
  the files are 16-bit (check with OpenCV, OIIO, Nuke…).

## Development and tests

```
bs-comfyui-sequence-io/
├── __init__.py            # node registration, WEB_DIRECTORY
├── sequence_io/
│   ├── config.py          # settings + permissions (config.json)
│   ├── nodes.py           # node class / display name mappings
│   ├── paths.py           # host path resolution and access checks (cross-platform)
│   ├── sequence.py        # sequence detection, padding inference, templates, frame selection
│   ├── codecs.py          # PNG/JPG (OpenCV, PIL fallback) and EXR (OpenEXR, OpenCV fallback)
│   ├── color.py           # sRGB <-> linear, (un)premultiply
│   ├── common.py          # thread pool with cancellation, progress, memory guard, VIDEO output
│   ├── loader.py          # Load*Sequence nodes
│   ├── saver.py           # Save*Sequence nodes
│   └── jobs.py            # background write queue
├── web/sequence_io.js     # job panel, node summaries
├── examples/              # drag-and-drop workflow(s)
└── tests/                 # self-contained test suite (fake ComfyUI modules)
```

Run the tests with the Python of your ComfyUI (no pytest needed):

```bash
python tests/selftest.py
```

If OpenEXR is installed in a separate folder, point `SEQUENCE_IO_EXTRA_PYTHONPATH` to it. The suite
covers sequence detection, permissions, every codec/compression round trip, the nodes (PNG 8/16 with
alpha and metadata, JPG, EXR colour/alpha/layers, background jobs, cancellation, interruption, missing
frames, RAM guard) and the config file.

## Guía rápida (ES)

1. Copia la carpeta en `ComfyUI/custom_nodes/` e instala `requirements.txt` con el Python de ComfyUI
   (`opencv-python` y `OpenEXR`). Reinicia.
2. Nodos en **image → sequence**: *Load PNG/JPG/EXR Sequence* y *Save PNG/JPG/EXR Sequence*.
3. Escribe o pega en `folder` la ruta de una carpeta del **host** (donde corre ComfyUI, sea
   Windows, Linux o mac): absoluta (`E:\renders\shot010\exr`, `/mnt/renders/shot010/exr`), relativa
   a `output`/`input`, o la ruta de un solo frame. El loader detecta la secuencia (la más larga de
   la carpeta); para elegir otra, pon su patrón en `pattern` (`beauty.####.exr`).
4. Para trabajar **fuera de `output`** añade la carpeta a `allowed_roots` en
   `<carpeta user de ComfyUI>/default/sequence_io/config.json` (crea el archivo si no existe), p. ej.
   `{"allowed_roots": ["E:\\proyectos", "/mnt/renders"]}`, o pon `"allow_any_path": true`. Se aplica
   en la siguiente ejecución, sin reiniciar. Por defecto los nodos solo ven `output`/`input`/`temp`,
   como los nodos nativos.
5. Loader: `fps` fija la velocidad que sale por `fps` y `video` (0 = leerla de los metadatos);
   `frame_range` (`1001-1100`), `skip_first_frames` / `frame_count` / `frame_step` para trabajar por
   tramos; `missing_frames` para huecos; en EXR, `layer`, `colorspace`, `exposure`, `clamp`, `alpha_mode`.
6. Saver: `filename` con `#` (`shot010.####` → `shot010.1001.exr`), `start_number` (1001),
   `existing_files`, `write_mode = background` para que la escritura no bloquee el grafo, y las
   opciones del formato (PNG 8/16 bits ± alpha, JPG calidad/submuestreo, EXR half/float +
   compresión + sRGB→lineal + alpha/premultiplicado).
7. La salida `video` del loader se conecta directamente a *Save Video* de ComfyUI; `folder` del saver
   se puede conectar al `folder` de un loader para encadenar pasos en el mismo workflow.
8. Rendimiento: un solo tensor reservado de golpe, decodificación/codificación en paralelo (hilos que
   liberan el GIL), escritura atómica, caché por nombre+tamaño+fecha y guarda de RAM con mensaje claro.

---

Copyright © 2026 Enob-Studio S.L. and Juan Gea — GPL-3.0-only.
