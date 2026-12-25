# Lessons

The first lessons were learned on parts built with [Kiln](https://github.com/elithril/blender-kiln) by Nicolas Dolphens.

Each one comes from a real build that went wrong and the fix that worked there. They are **candidates**: seen to help on the parts they came from, not yet proven by runs with and without them. A lesson is marked proven only after that test, and dropped if it does not help.

## Cameras and measuring
- **Read the depth from two photos at a wide angle.** Two photos from nearly the same direction can agree and both be wrong by centimetres.
- **Use a straight front view for anything wide and thin.** Views from behind do not show a leading edge.
- **After the first build, compare the mesh with every solved point, in mm.** The fault is often already in that list.
- **Before dropping a point that disagrees, ask a third photo.** The dropped one may be the right one.
- **Dark photo: brighten it first, then trace.** The point where a surface fades into shadow is the end of the light, not of the surface.
- **A cropped photo needs its real picture centre.** Match it to the uncropped copy or solve for the centre.

## Surfaces
- **Two guide lines close together make a ridge.** Keep 25 mm or more between them, except at a real crease.
- **A crease that meets an opening runs into its edge.** Faded out just before, it leaves a lump.
- **Every sharp line needs mesh rows on both sides.** Large triangles across a crease show as waves and drips.
- **A calm hollow is one simple formula between two smooth border curves.** Following every point gives lobes.
- **Read the bend of a fold from the points on both sides; never type a guess.** A surface that misses its own points by more than 8 mm has a wrong fold.
- **Forms that flow into each other are one skin with a fillet.** Separate plates pushed together never look moulded.

- **Judge a smooth surface by its reflection, not in clay.** White dots on black show a ripple of 0.1 mm that a clay picture hides (`KIT dots`).
- **At a crease, look at the dots on both sides.** They must stay calm right up to the line; a smear beside it means the crease leaked into the panel.

## Openings and edges
- **Smoothing a whole outline at once makes it limp.** Straight runs stay straight; only corners are round, each with its own radius.
- **A sheet that goes into an opening runs on out of sight.** A cut end in the middle of an opening is the first thing seen.
- **An opening needs something dark behind it.** Otherwise the floor or the sky shows through.
- **The turned-in edge eats into the opening.** Draw the size you want to see plus the edge.

## Fit
- **Cut-outs follow the neighbour's measured outline, 2-3 mm away.** The outline in the photo belongs to a slightly different object.
- **Look closely at every joint, left and right.** Real objects and 3D models can be a few mm uneven.
- **Hidden pieces cut through neighbours unseen.** Run the gap check right after the first export.

## Texture layout
- **Lay out a long bent strip along its bend, in real metres.** One stretched sliver can turn a whole weave grey.
- **Weld pieces for shape and shading only.** Keep each piece's own texture layout, with borders along creases.

## Checking
- **Every check gets one test that must fail.** "Nothing to compare" is not a pass.
- **Small forms are what is missing after round one.** Tick them off a written list.
- **Eight fixed views do not cover a part.** Walk all the way round before calling it finished.
- **Make the build delete its old file first.** Otherwise you judge yesterday's part.
