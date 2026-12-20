# Single-image conditioning kit

This folder is a shared, read-only workspace. Each agent receives an image and a separate writable job directory. All scripts run locally. Use Python 3.10+ with the dependencies in requirements.txt.

- [ASTRA.md](ASTRA.md) contains the annotation prompt.
- [AGENT.md](AGENT.md) explains how to check and correct an annotation with local tools.
- compact.py expands a compact answer to a full scene JSON using the supplied image.
- preview.py accepts either compact or expanded JSON and produces checks and A–J conditioning inputs.

## Run from this folder

```sh
python -m pip install -r requirements.txt
python -B preview.py JOB/answer.json --image IMAGE --out JOB/review --overlay --strict
```

Replace JOB and IMAGE with the assigned paths. The image provides the coordinate system for the compact answer. Expanded JSON includes these dimensions, so it also works without a reference image. Inputs are never cropped or modified. The viewer uses a display copy for inspection.

For a JSON-only result without rendering, run

```sh
python -B compact.py JOB/answer.json --image IMAGE --out JOB/scene.json
```

The integrated review command writes the expanded annotation to review/scene.json. Open review/index.html for inspection or review/model-inputs.html for the clean layouts. Only the files under review/conditions/ are generator inputs. Do not share a writable job directory between agents.

## Matched conditions

| ID | Files under conditions/ | Generator input |
|---|---|---|
| A | A.txt | Shared caption |
| B | B.json | Caption and object descriptions |
| C | C.json | B plus normalized 2D rectangles |
| D | D.json | B plus image dimensions, camera and oriented 3D cuboids |
| E | E.json + E.png | Caption, bindings and coloured 2D outlines |
| F | F.json + F.png | Caption, bindings and depth-tinted 3D wireframes |
| G | G.json + G.png | Caption, colour-to-description mapping and solid rectangles |
| H | H.json + H.png | Same mapping and caption with solid projected cuboids |
| I | I.json | C plus depth_z_m for each rectangle |
| J | J.json + J.png | H with depth tint disabled, retaining visibility and bindings |

C and D are alternative representations. D omits explicit 2D boxes. E–H and J use identical JSON containing the caption and a colour key for each object. Each entry has id, label, desc and color. Compare E with G or F with H to vary outline versus fill while holding the text fixed. Binding colours identify objects independently of surface colours. G paints rectangles from far to near using centre depth, so overlapping regions carry a depth-order cue. H resolves visibility by ray–cuboid intersection at each pixel. E and F draw transparent interiors, so rear outlines remain visible inside front boxes. At line crossings E uses centre depth and F interpolates inverse depth along projected edges, retaining the nearest edge. For G, centre depth is an approximation because rectangles have no intrinsic depth. H can change the winning object within one overlap.

F and H tint the binding hue toward white by up to 42% for logarithmic scene depth plus up to 20% for the position between the individual cuboid’s near and far z. This preserves local contrast for long-distance scenes. The colour key gives the unshaded base colour. Brightness is a qualitative cue and cannot be decoded as absolute distance across hues. Depth limits and colours remain fixed when toggling types. The checks record centre depths, base colours and G/H fill pixels. A fully covered box can have zero visible fill.

For a controlled comparison, use **--flat-depth** to keep exact base colours and preserve depth testing. With **--mono-wire**, E and F contain monochrome outlines and pair with the caption and description list from B. This optional ablation omits the colour key because the image carries no instance colours. The default F and H vary both projected shape and depth shading relative to E and G. Run the flat-depth variant to isolate the effect of geometry.
 For symmetric cuboids, images alone cannot distinguish a 180° reversal of facing. D retains the rotation.

## Two controls derived from the same annotation

Compare C with I to isolate the effect of explicit centre depth. I copies center_m[2] directly, including ties. This is forward depth, not distance along the viewing ray. Treat proxy and planar depths as layout conventions. D adds camera, dimensions, rotations and positions.

Compare H with J to isolate depth shading. J retains the same perspective, face outlines and per-pixel occlusion. The --flat-depth option makes H and J identical, so skip that duplicate in studies.

## Scene complexity

The full viewer has a Scene complexity panel. scene_complexity.json is also included in checks.json. These fields are for analysis only and stay out of all ten conditions. Astra supplies the seven observations described in ASTRA.md. For older files unknown observations default to null. The renderer counts all annotated elements, including surfaces, and determines dominant geometry by count (mixed on ties). It also records repeated category names, truncation and whether any object rests on another annotated element. It cannot infer actual visual occlusion from overlapping rectangles alone.

## Options and checks

- **--image PHOTO** enables the photo toggle and puts orange observed boxes and cyan 3D wireframes on the photo in projection.png. Images must match the original aspect ratio and orientation. Without an image the diagnostic background is white.
- **--overlay** starts the viewer with overlays on and saves E.overlay.png through H.overlay.png plus J.overlay.png. Clean layout PNGs always use a white background. C corresponds to E and D to F. A and B lack spatial coordinates.
- **--boxes observed** uses independent 2D measurements for C/E/G/I. **--boxes projected** instead uses the clipped enclosing rectangles of the same cuboids as D/F/H/J. The checks always retain independent observations. Clipping does not reconstruct occluded pixels.
- **--grid** adds a ground grid to F/H/J only. It is off by default to avoid an extra cue. Requires camera height. **--seed 42** sets the palette seed.
- **--iou 0.5** sets the overlap review threshold. **--strict** returns 1 for review flags after writing results, 0 for no flags. Invalid input returns 2. checks.json records normalized unclipped projected bounds, clipped bounds, overlap, near-plane clipping, applicable support gaps and visible fill pixel counts. A missing colour can reflect occlusion or a tiny target. Contact checks assume flat support, and do not prove horizontal containment or physical plausibility.

## Compatibility

Use the field contract in ASTRA.md. New records omit the schema field. Existing scene-plan/3 and /4 records with camera-relative centre, size and heading or rotation are supported, as are /4.1 segment records with visible_trunk.axes_camera. Missing roll is assumed zero when explicitly null. Older objects without renderable 3D geometry are flagged and omitted from the paired object lists. For a clean experiment, review mismatched scopes such as a whole-tree 2D box paired with just a trunk segment. The original records are never edited.