# Method: a part from photos, measured

The way of working comes from [Kiln](https://github.com/elithril/blender-kiln) by Nicolas Dolphens: build in rounds, a fresh look, measure the exported file.

How `/clayboard:make` works. Metres, glTF Y-up, front +Z, left +X. Every size comes from a photo or from the user.

## 1. Understand it
- Write `understanding.md`: what the part is for, every piece, how it is mounted, what is behind each opening.
- List **every opening and every small form** (rims, folds, lips, slots) with its rough size in mm. This list is ticked off at the end.
- For each opening: is it a hole, a pocket, or a notch in the edge? For each vent: raised or recessed? Decide on a close-up, not on the whole photo.
- Put one photo aside. It is the exam at the end.

## 2. Solve the cameras
- `KIT grid` enlarges a photo with a pixel grid. Pick 8 or more sharp points per photo, spread over depth.
- Part on something whose shape you have: `KIT camlib solve`. Part on its own: `KIT bundle`, with one known length.
- A miss of 2-5 mm is good. A point over 10 mm is a wrong pick: look again, do not average it away.

## 3. Measure lines in 3D
- `KIT lift` and `KIT lift3`: the same corner or line in two or more photos becomes a 3D point or curve.
- Depth needs two photos taken from clearly different directions. A front photo alone cannot show depth.
- Draw every curve over a **third** photo (`KIT overlay --curves`) before building on it.
- Measure the openings before the surface around them. Their edges are real points on the skin.

## 4. Build from the numbers
- Write `build.py` in the job folder. `surf.py` makes calm surfaces from edges, a few guide lines and creases; its header explains each function. Import it from the folder that `KIT where` prints.
- An opening is straight or gently curved runs plus a measured radius per corner, never one smooth closed curve.
- **Creases.** First decide on a close-up: sharp, or rounded with a radius? A sharp one is a line both sides share, with mesh rows along it, and each side stays calm right up to it. A rounded one keeps the same radius along its length. A crease that dies out does so slowly, over many times its own width.
- Few guide lines, 25 mm apart or more. A stiff surface that misses one doubtful point beats a wavy one that hits them all.
- Save with `save_parts`, export with `KIT assemble`. Delete the old GLB first, so a failed build cannot pass as a new one.

## 5. Check the exported file
- `KIT verify part.glb`: open edges, slivers, turned faces, UV faults, floating pieces, size.
- `KIT gap part.glb neighbours.glb`: what it cuts into, and the gap along each edge.
- `KIT dent part.glb dent.png`: ripples and dents show in colour.
- `KIT dots part.glb dots.png`: **the reflection test, for every smooth or shiny surface.** The part becomes a black mirror in a black room full of white dots. Rows must run on in calm curves; dots that pinch, smear or jump show a dent, a ripple or a bad crease that clay pictures hide. At a real crease the rows may break once, cleanly. It also prints the wobble in degrees and the worst places. Do it after the first export and after every change to a surface, and compare the numbers. Hammered, cast or carved surfaces are allowed to wobble: compare with the photo.
- `KIT overlay --mesh`: outline and edges over each photo, front **and** side.
- `KIT render`: clay and stripe pictures. Look from all sides, also from behind and below.

## 6. The three checks before it is done
1. **The openings, one by one.** Go down the list from step 1 with a close picture beside the photo. Not "looks right": yes or no for each.
2. **The held-back photo.** Solve its camera from points that were not used for building, lay the part over it, and write down the miss in mm.
3. **A fresh look, for a hard part.** Have a helper agent in this chat see only photos and pictures, not your notes, and name the three worst differences.

Fix the worst faults first. **Two rounds at most**; after that, hand over and say what is still off.

## Say how sure you are
**Measured**: read from photos at a known scale. **Inferred**: worked out, tested against a photo. **Unknown**: no photo shows it, so it is built plain.
