#!/usr/bin/env bash
# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job.
# WHEEL-SPECIFIC: JOB path and refs/rl-00.png. Pattern: one rebuild + one camera fit per depth value.
# Pitfall: the fit uses --load out/fit-rl00-wheel.json; that hung > 10 min on a second GLB (unexplained).
# Untested workaround: pass --init with the solved angles; watch it with a deadline.
# Depth-hypothesis sweep: build variants and fit the rl-00 camera on each.
# Usage (repo root): py tools/memcap.py --gb 10 -- bash <job>/src/hyp.sh <param> <v1> <v2> ...   e.g.  hyp.sh dish 14 22 28
set -u
JOB=.tmp/parts-v2/steering-wheel-madtrace-podium
BL="/c/Program Files/Blender Foundation/Blender 5.0/blender.exe"
PARAM=$1; shift
EXTRA=${HYP_EXTRA:-}
for v in "$@"; do
  TAG="h-$PARAM-$v"
  "$BL" --background --factory-startup --python $JOB/src/build.py -- --tag $TAG --$PARAM $v $EXTRA > $JOB/out/build-$TAG.log 2>&1
  grep -E "Error|Traceback|assert" $JOB/out/build-$TAG.log
  py $JOB/src/fit_cam.py --glb out/$TAG.glb --photo refs/rl-00.png --name rl00-$TAG --load out/fit-rl00-wheel.json 2>&1 | tail -1
done
