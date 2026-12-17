# BS Save PNG Sequence

Writes an IMAGE batch as a numbered PNG sequence, 8 or 16 bits per channel, with or without alpha, in any allowed folder of the ComfyUI host. Put it at the end of a chain, after the node that makes the frames.

## How to use
1. Connect your frames to `images`, and a MASK to `mask` if you want alpha.
2. Type or paste the destination in `folder`: an absolute path on the ComfyUI host, or a path relative to ComfyUI's output folder (empty = output). A folder that does not exist yet is created.
3. Folders outside ComfyUI's output folder must be listed in `allowed_roots` of `<ComfyUI user dir>/default/sequence_io/config.json` (or set `"allow_any_path": true` there); the next run picks the change up.
4. Set `filename` and `start_number`, then queue.

## Settings that matter
- **folder**: empty writes to ComfyUI's output; a relative path is a subfolder of output.
- **filename**: the last run of `#` is the zero-padded frame number: `shot010.####` with `start_number` 1001 gives `shot010.1001.png`. Without `#`, `_####` is added. A subfolder such as `v003/shot010.####` is created.
- **start_number**: number of the first frame (1001 is the usual VFX start).
- **fps**: stored in every PNG, so a loader with `fps` 0 recovers it. Link it from the loader's `fps` output to keep the rate.
- **existing_files**: `overwrite`, `skip` (write only the missing frames) or `error`.
- **write_mode**: `blocking` shows the progress bar and obeys Cancel; `background` queues the write and lets the graph go on, with progress in a small panel at the bottom right. Use `blocking` when a later node reads these frames.
- **bit_depth**: `16` keeps more precision for grading and compositing; `8` for review.
- **alpha**: `auto` uses a 4th image channel, else the `mask` input if connected; `mask` writes the mask as alpha; `mask_inverted` writes 1 - mask; `none` writes RGB.
- **compression**: zlib 0 to 9, default 4; lower is faster, higher is smaller.
- **embed_workflow**: stores the prompt and workflow in every PNG, like Save Image.

## Outputs
- **folder**: absolute folder written; link it to a loader's `folder` to read the frames back.
- **frame_count**: number of frames in the batch.

## Tips
- A mask from Load Image is inverted (1 = transparent): use `mask_inverted` with it. A loader mask with `mask_output` = `alpha` goes in with `mask`.
- One mask is used for every frame; otherwise the mask needs as many frames as `images`. It is resized to the frames.
- Delete some frames and queue again: the node notices the missing files and runs; with `skip` it writes only those.
- `preview` shows the first frame, all frames or none in the node; previews never go to the destination.
