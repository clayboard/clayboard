# Method: scripted part from photos (bench copy)

Bench copy of the `scripted-part-from-photos` skill, with every pointer to other folders removed. Work only in
your job folder. `<scripts>` = the helper-scripts folder named in your brief (absolute path; read-only: import from
it, never write there).

## Overview
Do not model while looking at photos. Three separate programs:

1. **Measure in the photo** (normal Python, OpenCV + shapely): photos -> true millimetres -> build-ready 2D rings.
2. **Build solids from the numbers** (Blender 5 headless, no bpy.ops for geometry): rings -> closed solids.
3. **Compare with the photo** (normal Python): solve the photo's camera on the silhouette, read a difference map.

Every outline is traced, every size has a source, every depth guess is tagged and is a command-line knob.

## Job layout (inside your job folder)
```
photos/          the photos you were given
src/             trace.py, prep.py, build.py, fit_cam.py (patterns in <scripts>/wheel_job/)
out/             trace.json, shapes.json, shapes.png, part.glb, report json, fit-*.json/png
renders/         your own look renders
```

## The seven steps

### 1. Sort the photos; say what each can prove
One table: photo, exact product or not, angle, proves, cannot prove. Typical verdict: two face-ons prove every
outline; 3/4 photos only, so every z is INFERRED and unseen faces (back, mounts) are UNKNOWN and built plain.

### 2. True scale from a hard dimension INSIDE the photo you measure
- Anchor each photo on its own known size (bolt circle, OD, thread inserts found by colour). One factor per photo.
- Cross-check with a second anchor at another depth. A close camera inflates near features (about 5 %).
- Never mix scales between photos (two face-ons of one part can disagree by 5 %).
- Scale ratio between two depth planes in ONE face-on photo gives a depth estimate. Record it as a hypothesis.

### 3. Trace outlines in true mm (`<scripts>/photo_trace.py`, pattern `<scripts>/wheel_job/trace.py`)
- Clean silhouettes: `object_mask` + `outer_contour` + `to_mm`. Round parts: polar trace of outer / inner edge r(theta).
- Black on black: `grid_crop` (CLAHE + labelled mm grid), open the PNG, read points off the grid.
- Register photo B into photo A's frame on shared landmarks (`register`).
- Count repeated features on a close-up.
- Decide each feature's SIGN (raised, recessed, scooped, flared) on a detail crop, not the whole photo.

### 4. 2D shapes outside Blender (`<scripts>/shape_prep.py`, pattern `<scripts>/wheel_job/prep.py`) -> `out/shapes.json`
- Symmetrise (`sym`), smooth polar radii, resample.
- Regions by set operations: raised = outline minus (neighbours grown by the gap).
- Edge treatments as offset rings: chamfer = `with_inset(g, c)`; quarter round = `with_round(g, R, n)`.
- Cutters get an overshoot ring on both ends (`one(g.buffer(-OV))`, `one(g.buffer(W + OV))`).
- Dense station tables for lofts (position, centre, width, thickness, rise, section exponent).
- Assert piece counts after every set operation. Save `out/shapes.png` and look at it before any 3D.

### 5. Build solids by script (`<scripts>/solid_helpers.py`, pattern `<scripts>/wheel_job/build.py`)
- `MB` vertex-dictionary mesh builder: shared ring points are shared vertices, watertight by construction.
- `stack(mb, [(ring, z), ...])`: same ring twice = wall, different rings = zipped slope. Prisms, chamfers, rounds, cutters.
- `zipper` between offset rings (never "polygon with a hole" on a slope). `lathe(mb, [(r, z), ...], cx, cy)` for
  turned parts. `prism_y` for side scoops, `radial_box` for flutes.
- `boolean(target, cutter, op)`: EXACT via an evaluated copy, prints tris / volume / open edges, asserts non-empty.
- Representation: traced prism for CNC plates, lathe for turned parts, sweep for rims and tubes, loft for sections
  that change, boolean cuts for bores / pockets / scoops.
- Every z is a named constant at the top AND a command-line option.
- `finalize(ob, mat, sharp)`: weld, normals, UV, axis map mm -> glTF metres, one named material, sharp by angle.
  kebab-case object names. Export GLB.

**Rules that keep booleans clean:**
1. Never union coplanar walls: build separate closed shells and `join()` them into one object.
2. Cutters overshoot: no cutter edge ever lies exactly on a target face.
3. A lathe that should blend into a floor starts slightly below it, not tangent.
4. Order cuts and unions on purpose (pocket first, then turrets).
5. Read every `bool` log line; any open edge or a DIFFERENCE that grows volume is a bug at that line.

### 6. Look at it
Use the look tool named in your brief (the same views the judges see). Look often; fix what you see.

### 7. Solve the photo's camera and compare (`<scripts>/camera_fit.py`, CLI pattern `<scripts>/wheel_job/fit_cam.py`)
- Pinhole camera, 7 free numbers: az, el, roll, distance, scale, target x / y.
- Photo mask = not the backdrop; fill small glints in BOTH masks; real windows stay holes.
- Nelder-Mead on 1 - IoU, three shrinking rounds. Output: photo with model outline + difference map (red = photo
  only, blue = model only). Sweep the depth knobs and keep the best value per hypothesis.

## Honest depth tagging
- **OBSERVED**: measured in a photo with a scale anchor (outlines, positions, diameters).
- **INFERRED**: derived (perspective ratio, 3/4 wall estimate). Must be a knob and tested at a solved camera.
- **UNKNOWN**: no photo shows it. Build it plain; never invent detail there.

## Helpers
| file | runs in | does |
|---|---|---|
| `<scripts>/photo_trace.py` | py | mask, contour, px -> mm, blobs, ring radius, landmark `register`, `grid_crop` |
| `<scripts>/shape_prep.py` | py (shapely) | `sym`, `mirror_x`, `resample_closed`, `spline_through`, `ring` / `poly_json`, `with_inset`, `with_round`, `one`, `smooth` |
| `<scripts>/solid_helpers.py` | Blender 5 | `MB`, `cap`, `wall`, `zipper`, `stack`, `lathe`, `arc`, `prism_y`, `radial_box`, `boolean`, `mirrored`, `join`, `stats`, `finalize` |
| `<scripts>/camera_fit.py` | py (trimesh) | `photo_mask`, `load_model`, `project`, `model_mask`, `iou`, `make_loss`, `fit`, `write_overlay` |

Import from a job script: `sys.path.insert(0, r"<scripts>")`. The `wheel_job` files are patterns only: their
shell wrappers hard-code another job's folder, so write your own runner; never run them as they are.

## Run
- Windows 11. Run Python scripts with the full Python path your brief gives, never bare `python`. Inline `-c` code over 200 characters may be blocked: write a file.
- Blender's Python has no shapely: 2D set operations run in the normal Python step first.

## Done means
Every solid 0 open edges; `shapes.png` checked; looked at from the judges' views; camera fit IoU recorded with the
hypothesis values tried; `out/part.glb` written in the required axes and millimetres.
