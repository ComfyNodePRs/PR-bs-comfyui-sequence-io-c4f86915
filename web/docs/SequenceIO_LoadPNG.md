# BS Load PNG Sequence

Loads a numbered PNG sequence (8 or 16 bits, with or without alpha) from a folder of the ComfyUI host as an IMAGE batch, like a video. Its outputs feed any image or video node, or ComfyUI's Save Video.

## How to use
1. Click **Browse sequence…** at the bottom of the node. The dialog shows the host's folders on the left and the PNG sequences of the open folder on the right, with thumbnail, frame range, size and missing frames.
2. To leave ComfyUI's output, input and temp folders, tick **Allow any folder on this host** at the top of the dialog. ComfyUI keeps the setting for every user; if it is greyed out, it is locked in the pack's settings.
3. Pick a root, open folders, or paste a host path in the path bar and press Enter. Pasting the path of one frame opens its folder.
4. Click **Load** on a sequence (or double-click it): `folder` and `pattern` are filled in. **Use this folder** fills `folder` and sets `pattern` to `*`, unless the folder holds a single sequence.
5. Set `fps`, then queue. The node shows frames, size, fps and folder under its widgets after it runs.

You can also type or paste the path straight into `folder`; folders outside ComfyUI's own need the switch above or `allowed_roots` in `<ComfyUI user dir>/default/sequence_io/config.json`.

## Settings that matter
- **pattern**: `*` loads the longest sequence in the folder. A template such as `render_####.png` or a glob such as `render_*.png` picks one; matching ignores case.
- **frame_range**: frame numbers, not positions: `1001-1100`, `1001-`, `-1100`, or one number. Empty loads all.
- **skip_first_frames / frame_count / frame_step**: applied after the range, in that order. Use them to load long sequences in chunks.
- **fps**: default 24. Set 0 to read the rate saved with the sequence (sidecar JSON, then the PNG's own text chunk), else 24.
- **missing_frames**: `error` stops on gaps, `skip` drops them, `hold_previous` repeats the previous frame.
- **mask_output**: `alpha` gives the alpha channel (opaque = 1); `inverted_alpha` gives 1 - alpha, as ComfyUI's Load Image does.

## Outputs
- **images**: the frames, N x H x W x 3; greyscale is expanded to RGB, 16-bit keeps its precision.
- **mask**: the alpha per frame. Without alpha it is a small 64 x 64 mask (all ones for `alpha`, zeros for `inverted_alpha`).
- **video**: the batch with its fps, ready for Save Video (on ComfyUI builds with the video API).
- **frame_count**, **fps**, **folder**: number of frames loaded, the rate used, the absolute folder.

## Tips
- A sequence is the files that share name, padding and extension and differ only in the last group of digits: `beauty.1001.png` gives `beauty.####.png`. Unnumbered files load in name order.
- All frames must have the same size; the error names the frame that differs.
- If the batch would not fit in free RAM the node stops before loading and tells you the size: load fewer frames with the range and chunk settings.
- Re-queueing with unchanged files reads nothing again.
