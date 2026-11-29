# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job. Left whole (44 lines).
# WHEEL-SPECIFIC: the crop windows per photo (fractions of width/height) and the three named groups.
# REUSABLE: crop() (CLAHE so black-on-black reads) and stack(); edit the windows for a new part.
"""Detail crops for build decisions (CLAHE so black-on-black reads)."""
import sys
from pathlib import Path

import cv2
import numpy as np

J = Path(__file__).resolve().parents[1]


def crop(name, x0, y0, x1, y1, out_w=900, clahe=True):
    im = cv2.imread(str(J / 'refs' / name))
    H, W = im.shape[:2]
    c = im[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)]
    if clahe:
        lab = cv2.cvtColor(c, cv2.COLOR_BGR2LAB)
        lab[..., 0] = cv2.createCLAHE(3.0, (8, 8)).apply(lab[..., 0])
        c = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    s = out_w / c.shape[1]
    c = cv2.resize(c, (out_w, int(c.shape[0] * s)), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    cv2.putText(c, name, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
    return c


def stack(rows, path):
    hs = []
    for r in rows:
        h = min(i.shape[0] for i in r)
        hs.append(np.hstack([i[:h] for i in r]))
    w = min(i.shape[1] for i in hs)
    cv2.imwrite(str(J / 'out' / path), np.vstack([i[:, :w] for i in hs]))


which = sys.argv[1]
if which == 'ledge':
    stack([[crop('rl-03.png', 0.10, 0.40, 0.90, 0.66, 1400)],
           [crop('rl-00.png', 0.36, 0.33, 0.62, 0.46, 1400)],
           [crop('rl-06.png', 0.45, 0.50, 1.00, 0.80, 1400)]], 'crop-ledge.png')
elif which == 'knob':
    stack([[crop('rl-04.png', 0.45, 0.45, 0.72, 0.72, 700), crop('rl-05.png', 0.28, 0.45, 0.58, 0.75, 700)],
           [crop('rl-00.png', 0.58, 0.56, 0.72, 0.70, 700), crop('rl-00.png', 0.38, 0.60, 0.50, 0.72, 700)]], 'crop-knob.png')
elif which == 'hub':
    stack([[crop('rl-00.png', 0.24, 0.50, 0.50, 0.76, 700), crop('rl-00.png', 0.60, 0.33, 0.80, 0.53, 700)],
           [crop('rl-00.png', 0.40, 0.42, 0.62, 0.62, 700), crop('rl-02.png', 0.30, 0.25, 0.75, 0.70, 700)]], 'crop-hub.png')
