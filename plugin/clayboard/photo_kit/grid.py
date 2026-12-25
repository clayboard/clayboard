# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Crop of a photo, enlarged, with a labelled grid in the photo's own pixels, for reading off points.

    python grid.py refs/ref7.jpg out.png --crop 600 800 1500 1500 --scale 2 --step 50 --bright 2

Read a pixel as (x label, y label).  --bright 2 opens up dark photos (1 = as is).
"""
import argparse

from PIL import Image, ImageDraw

Image.MAX_IMAGE_PIXELS = None


def crop_photo(path, crop=None, scale=1.0, bright=1.0):
    """Enlarged crop on grey (for cut-out PNGs), and the crop box actually used."""
    photo = Image.open(path).convert('RGBA')
    back = Image.new('RGBA', photo.size, (90, 90, 110, 255))
    back.alpha_composite(photo)
    box = tuple(crop) if crop else (0, 0, *photo.size)
    size = (round((box[2] - box[0]) * scale), round((box[3] - box[1]) * scale))
    out = back.convert('RGB').crop(box).resize(size, Image.LANCZOS)
    if bright != 1:
        out = out.point(lambda v: int(255 * (v / 255) ** (1 / bright)))
    return out, box


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('photo')
    ap.add_argument('out')
    ap.add_argument('--crop', type=int, nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'))
    ap.add_argument('--scale', type=float, default=1)
    ap.add_argument('--step', type=int, default=50)
    ap.add_argument('--bright', type=float, default=1)
    a = ap.parse_args()
    im, (x0, y0, x1, y1) = crop_photo(a.photo, a.crop, a.scale, a.bright)
    draw = ImageDraw.Draw(im, 'RGBA')
    for x in range(-(-x0 // a.step) * a.step, x1, a.step):
        px = (x - x0) * a.scale
        draw.line([px, 0, px, im.height], fill=(255, 60, 60, 110))
        for py in (1, im.height // 2):
            draw.text((px + 2, py), str(x), fill=(255, 220, 0, 255))
    for y in range(-(-y0 // a.step) * a.step, y1, a.step):
        py = (y - y0) * a.scale
        draw.line([0, py, im.width, py], fill=(60, 160, 255, 110))
        for px in (1, im.width // 2):
            draw.text((px, py + 1), str(y), fill=(0, 255, 220, 255))
    im.save(a.out)
    print(a.out, im.size)
