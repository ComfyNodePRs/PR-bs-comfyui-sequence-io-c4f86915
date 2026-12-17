# BS Save JPG Sequence

Writes an IMAGE batch as a numbered JPEG sequence in any allowed folder of the ComfyUI host, for review copies and light proxies. Put it at the end of a chain, after the node that makes the frames.

## How to use
1. Connect your frames to `images`. JPEG has no alpha, so there is no mask input.
2. Type or paste the destination in `folder`: an absolute path on the ComfyUI host, or a path relative to ComfyUI's output folder (empty = output). A folder that does not exist yet is created.
3. Folders outside ComfyUI's output folder must be listed in `allowed_roots` of `<ComfyUI user dir>/default/sequence_io/config.json` (or set `"allow_any_path": true` there); the next run picks the change up.
4. Set `filename` and `start_number`, then queue.

## Settings that matter
- **folder**: empty writes to ComfyUI's output; a relative path is a subfolder of output.
- **filename**: the last run of `#` is the zero-padded frame number: `shot010.####` with `start_number` 1001 gives `shot010.1001.jpg`. Without `#`, `_####` is added. A subfolder such as `v003/shot010.####` is created.
- **start_number**: number of the first frame (1001 is the usual VFX start).
- **existing_files**: `overwrite`, `skip` (write only the missing frames) or `error`.
- **write_mode**: `blocking` shows the progress bar and obeys Cancel; `background` queues the write and lets the graph go on, with progress in a small panel at the bottom right. Use `blocking` when a later node reads these frames.
- **quality**: default 95; keep 95 or more for review and VFX proxies.
- **chroma_subsampling**: `4:4:4` (default) keeps full colour detail; `4:2:0` gives the smallest files.
- **progressive** / **optimize**: progressive files; optimised Huffman tables for slightly smaller, slower writes.
- **write_sidecar**: turn it on to keep the fps. JPEG files carry no fps, so the rate is stored in `<prefix>sequence.json` next to the frames.

## Outputs
- **folder**: absolute folder written; link it to a loader's `folder` to read the frames back.
- **frame_count**: number of frames in the batch.

## Tips
- With `write_sidecar` on, Load JPG Sequence with `fps` 0 reads the rate back.
- Delete some frames and queue again: the node notices the missing files and runs; with `skip` it writes only those.
- `preview` shows the first frame, all frames or none in the node; previews never go to the destination.
