# BS Load JPG Sequence

Loads a numbered JPEG sequence (`.jpg` or `.jpeg`) from a folder of the ComfyUI host as an IMAGE batch, like a video. Its outputs feed any image or video node, or ComfyUI's Save Video.

## How to use
1. Type or paste the sequence's folder in `folder`: an absolute path on the ComfyUI host, a path relative to ComfyUI's output (or input) folder, or the path of one frame, which uses its folder and its sequence.
2. Leave `pattern` at `*` to take the longest JPG sequence of the folder, or name one: `beauty.####.jpg` or `beauty_*.jpg`.
3. Folders outside ComfyUI's output, input and temp folders must be listed in `allowed_roots` of `<ComfyUI user dir>/default/sequence_io/config.json` (or set `"allow_any_path": true` there); the next run picks the change up.
4. Set `fps`, then queue. The node shows frames, size, fps and folder under its widgets after it runs.

## Settings that matter
- **pattern**: `*` loads the longest sequence in the folder. A template such as `plate_####.jpg` or a glob such as `plate_*.jpg` picks one; matching ignores case.
- **frame_range**: frame numbers, not positions: `1001-1100`, `1001-`, `-1100`, or one number. Empty loads all.
- **skip_first_frames / frame_count / frame_step**: applied after the range, in that order. Use them to load long sequences in chunks.
- **fps**: default 24. Set 0 to read the rate from the sequence's sidecar JSON (written by Save JPG Sequence with `write_sidecar`), else 24.
- **missing_frames**: `error` stops on gaps, `skip` drops them, `hold_previous` repeats the previous frame.

## Outputs
- **images**: the frames, N x H x W x 3; greyscale is expanded to RGB.
- **mask**: JPEG has no alpha, so this is a small 64 x 64 mask (all ones, or zeros with `mask_output` = `inverted_alpha`).
- **video**: the batch with its fps, ready for Save Video (on ComfyUI builds with the video API).
- **frame_count**, **fps**, **folder**: number of frames loaded, the rate used, the absolute folder.

## Tips
- A sequence is the files that share name, padding and extension and differ only in the last group of digits: `plate.1001.jpg` gives `plate.####.jpg`. Unnumbered files load in name order.
- EXIF rotation is ignored: frames load as stored.
- All frames must have the same size; the error names the frame that differs.
- If the batch would not fit in free RAM the node stops before loading and tells you the size: load fewer frames with the range and chunk settings.
