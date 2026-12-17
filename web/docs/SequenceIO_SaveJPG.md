# BS Save JPG Sequence

Writes an IMAGE batch as a numbered JPEG sequence in any allowed folder of the ComfyUI host, for review copies and light proxies. Put it at the end of a chain, after the node that makes the frames.

## How to use
1. Connect your frames to `images`. JPEG has no alpha, so there is no mask input.
2. Click **Choose folder…** at the bottom of the node. Ticking **Allow any folder on this host** at the top of the dialog lets the node write outside ComfyUI's output folder; ComfyUI keeps the setting for every user, and it is greyed out when the pack's settings lock it.
3. Open the destination (or paste a host path and press Enter), create one with **+ New folder** if needed, and click **Save here** to fill `folder`.
4. The dialog footer shows the first file name that will be written and warns when a sequence with that name is already there. **Use name** copies an existing sequence's name into `filename`.
5. Set `filename` and `start_number`, then queue.

You can also type or paste the path straight into `folder`; folders outside ComfyUI's own need the switch above or `allowed_roots` in `<ComfyUI user dir>/default/sequence_io/config.json`.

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
