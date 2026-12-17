# BS Load EXR Sequence

Loads a numbered OpenEXR sequence (half or float, any compression, named layers) from a folder of the ComfyUI host as an IMAGE batch, converting linear light to the sRGB values ComfyUI expects. Its outputs feed any image or video node, or ComfyUI's Save Video.

## How to use
1. Click **Browse sequence…** at the bottom of the node. The dialog lists the host's folders and the EXR sequences of the open folder, with a thumbnail (shown linear to sRGB), frame range, size and missing frames.
2. To leave ComfyUI's output, input and temp folders, tick **Allow any folder on this host** at the top of the dialog. ComfyUI keeps the setting for every user; if it is greyed out, it is locked in the pack's settings.
3. Pick a root, open folders, or paste a host path (or one frame's path) in the path bar and press Enter.
4. Click **Load** on a sequence (or double-click it) to fill `folder` and `pattern`, set `layer` if you need one, then queue.

You can also type or paste the path straight into `folder`; folders outside ComfyUI's own need the switch above or `allowed_roots` in `<ComfyUI user dir>/default/sequence_io/config.json`.

## Settings that matter
- **pattern / frame_range / skip_first_frames / frame_count / frame_step / missing_frames**: as on the PNG loader. `frame_range` takes frame numbers (`1001-1100`).
- **fps**: default 24. Set 0 to read the rate saved with the sequence (sidecar JSON, then the EXR attribute), else 24.
- **layer**: empty reads the base RGBA or RGB (or a single Y or Z channel). Type a layer name such as `diffuse` to read `diffuse.R/G/B(/A)`; a wrong name gives an error that lists the layers in the file.
- **colorspace**: `linear_to_srgb` (default) for normal renders; `none` keeps the stored values for data passes.
- **exposure**: stops applied in linear before the conversion; +1 doubles the light.
- **clamp**: on (default) limits the result to 0..1, best for models. Off keeps values above 1.
- **alpha_mode**: `unpremultiply` divides RGB by alpha, for premultiplied renders; `straight` leaves RGB as is.
- **mask_output**: `alpha` (opaque = 1) or `inverted_alpha` (1 - alpha, the Load Image convention).

## Outputs
- **images**: the frames, N x H x W x 3, after alpha, exposure, colour and clamp, in that order.
- **mask**: the EXR alpha, clamped to 0..1. Without alpha it is a small 64 x 64 mask.
- **video**: the batch with its fps (on ComfyUI builds with the video API).
- **frame_count**, **fps**, **folder**: frames loaded, rate used, absolute folder.

## Tips
- Frames written by Save EXR Sequence with `srgb_to_linear` come back to the same values with the default `linear_to_srgb`.
- Frames whose data window is smaller than the display window are placed in the right spot; NaN and infinite values are cleaned.
- If the batch would not fit in free RAM the node stops before loading: load fewer frames with the range and chunk settings.
