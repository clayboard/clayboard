# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job. Generic for any <tag>-report.json written by a
# build in the style of build.py (flags open edges and objects over 2500 triangles).
"""Print the build report: big or open objects, shell stats, totals."""
import json
import sys
from pathlib import Path

tag = sys.argv[1] if len(sys.argv) > 1 else 'wheel'
r = json.loads((Path(__file__).resolve().parents[1] / 'out' / f'{tag}-report.json').read_text())
print('total tris', r['_total_tris'], 'params', r['_params'])
for k, v in r.items():
    if isinstance(v, dict) and 'tris' in v and (v['open_edges'] or v['tris'] > 2500):
        print(f"  {k:<22} tris {v['tris']:>6}  open {v['open_edges']:>4}  vol {v['volume_mm3']}")
print('shells', r.get('shells'))
