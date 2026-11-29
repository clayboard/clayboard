# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job. Fully generic contact sheet; left whole.
"""Contact sheet: py src/sheet.py <out.png> <cols> <cell_px> img1 img2 ...  (paths relative to the job folder)."""
import sys
from pathlib import Path

import cv2
import numpy as np

J = Path(__file__).resolve().parents[1]
out, cols, cell = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
cells = []
for p in sys.argv[4:]:
    im = cv2.imread(str(J / p))
    if im is None:
        im = np.full((cell, cell, 3), 40, np.uint8)
    h, w = im.shape[:2]
    s = cell / max(h, w)
    im = cv2.resize(im, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    pad = np.full((cell, cell, 3), 255, np.uint8)
    pad[:im.shape[0], :im.shape[1]] = im
    cv2.putText(pad, Path(p).stem, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
    cells.append(pad)
while len(cells) % cols:
    cells.append(np.full((cell, cell, 3), 255, np.uint8))
rows = [np.hstack(cells[i:i + cols]) for i in range(0, len(cells), cols)]
cv2.imwrite(str(J / out), np.vstack(rows))
print('wrote', J / out)
