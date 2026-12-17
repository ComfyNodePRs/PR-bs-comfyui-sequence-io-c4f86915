# BS Save EXR Sequence

Writes an IMAGE batch as a numbered OpenEXR sequence (16-bit half or 32-bit float, any OpenEXR compression), converting ComfyUI's sRGB values to linear light, with optional alpha. Put it at the end of a chain, after the node that makes the frames.

## How to use
1. Connect your frames to `images`, and a MASK to `mask` if you want alpha.
2. Click **Choose folder…** at the bottom of the node. Ticking **Allow any folder on this host** at the top of the dialog lets the node write outside ComfyUI's output folder; ComfyUI keeps the setting for every user, and it is greyed out when the pack's settings lock it.
3. Open the destination (or paste a host path and press Enter), create one with **+ New folder** if needed, and click **Save here** to fill `folder`. The footer shows the first file name and warns when that sequence already exists.
4. Set `filename` and `start_number`, then queue.

You can also type or paste the path straight into `folder`; folders outside ComfyUI's own need the switch above or `allowed_roots` in `<ComfyUI user dir>/default/sequence_io/config.json`.

## Settings that matter
- **folder / filename / start_number**: as on the PNG saver: `shot010.####` with `start_number` 1001 gives `shot010.1001.exr`; empty `folder` is ComfyUI's output.
- **fps**: stored in every file as an EXR attribute, so a loader with `fps` 0 recovers it.
- **existing_files** / **write_mode**: as on the PNG saver. Use `blocking` when a later node reads these frames.
- **pixel_type**: `half` (default) for colour; `float` for data passes or the most precision.
- **compression**: `zip` (default). Lossless: none, rle, zips, zip, piz. Lossy: pxr24 (float to 24 bit), b44 and b44a (with `half`), dwaa and dwab. Newer OpenEXR builds also offer htj2k32 and htj2k256.
- **dwa_compression_level**: only for dwaa/dwab; 45 is the OpenEXR default, lower means better quality and larger files.
- **colorspace**: `srgb_to_linear` (default) writes linear EXR from normal ComfyUI images; `none` writes the values as they are, for data.
- **alpha**: `auto` uses a 4th image channel, else the `mask` input if connected; `mask` or `mask_inverted` (1 - mask) take it from `mask`; `none` writes RGB.
- **alpha_mode**: `premultiply` multiplies RGB by alpha, the usual EXR convention for compositing; `straight` leaves RGB as is.

## Outputs
- **folder**: absolute folder written; link it to a loader's `folder`.
- **frame_count**: number of frames in the batch.

## Tips
- The conversion uses the exact sRGB curve without clamping; Load EXR Sequence with `linear_to_srgb` gives the same values back.
- If you premultiply here, load with `alpha_mode` = `unpremultiply` to get straight colour again.
- A mask from Load Image is inverted (1 = transparent): use `mask_inverted` with it. One mask is used for every frame.
- Each file records its frame number and colour space as attributes; `write_sidecar` also writes `<prefix>sequence.json`.
