# BS Save PNG Sequence

Writes an IMAGE batch as a numbered PNG sequence, 8 or 16 bits per channel, with or without alpha, in any allowed folder of the ComfyUI host. Put it at the end of a chain, after the node that makes the frames.

## How to use
1. Connect your frames to `images`, and a MASK to `mask` if you want alpha.
2. Click **Choose folder…** at the bottom of the node. Ticking **Allow any folder on this host** at the top of the dialog lets the node write outside ComfyUI's output folder; ComfyUI keeps the setting for every user, and it is greyed out when the pack's settings lock it.
3. Open the destination (or paste a host path and press Enter), create one with **+ New folder** if needed, and click **Save here** to fill `folder`.
4. The dialog footer shows the first file name that will be written and warns when a sequence with that name is already there. **Use name** copies an existing sequence's name into `filename`.
5. Set `filename` and `start_number`, then queue.

You can also type or paste the path straight into `folder`; folders outside ComfyUI's own need the switch above or `allowed_roots` in `<ComfyUI user dir>/default/sequence_io/config.json`.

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
