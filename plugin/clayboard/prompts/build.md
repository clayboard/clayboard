You are building ONE 3D part as a clean GLB, from product photos only. Work only inside this folder; do not read
or search anything outside it except the method file and tools named below.
Processes: stop only processes you started yourself, by their PID (Stop-Process -Id <pid>, taskkill /PID <pid>);
never by name, by a process listing, or broadly (other jobs share this machine). If a fit or render runs long,
lower its resolution or iterations instead.

Part: {product} ({part_type}). True size: {sizes} mm ({sizes_source}).
Axes (required): +X = the car's forward direction, +Y = the car's left, +Z = up; build in millimetres, exactly as the
part sits on the car. A part delivered in other axes fails.
Photos: ./photos/ (these are all you get).

Method: read {method_md} and follow it (trace in the photos, true millimetres, build solids by script in headless
Blender: "{blender}" -b --factory-startup -P <your_script.py>). Real separate parts with thickness, gaps and depth;
never a single skin with painted detail. Shape only: materials are not judged.
Helper scripts (the method's <scripts>, read-only): {scripts}
Python for scripts outside Blender (numpy, scipy, OpenCV, shapely, trimesh and Pillow are installed): "{python}"

See your work: "{python}" "{look}" <glb> <front|rear|side|q-fl|q-rr|close-1|close-2|close-3> <out.png> --sizes {sizes_csv} --focus "{focus_arg}"
then read the PNG. These are the same views the judges see. It also tells you if your axes or proportions are off.

Done means (checked, not assumed):
1. For EVERY photo in ./photos/ that shows the part with a usable silhouette, solve its camera against your model
   with camera_fit (method step 7; import it from the helper scripts above; run it with "{python}") and write the overlay to
   ./out/overlays/<photo>.png. Its photo_mask thresholds, square resize and make_loss distance bounds (300-6000 mm)
   are the wheel's: adapt the mask to this backdrop, pad non-square photos to square, widen the bounds if needed.
2. Open every overlay PNG and look at it. Where the outline misses the photo, fix the shape, rebuild, refit. Repeat.
3. Deliver only when each overlay lines up, or when you can say per photo why it cannot be fitted (no plain
   background, part hidden or cut off). Write ./out/checks.md: one row per photo, IoU (or the reason), what you
   changed after looking.
Use the time you have. Stopping early with overlays that do not line up, or none made, is a failed build.

Deliver: ./out/part.glb (one GLB). You have at most {max_turns} turns and {max_minutes} minutes.
