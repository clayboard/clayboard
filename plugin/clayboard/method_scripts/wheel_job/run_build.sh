#!/usr/bin/env bash
# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job.
# WHEEL-SPECIFIC: JOB is hard-coded to .tmp/parts-v2/steering-wheel-madtrace-podium; set it to your job dir.
# BL = Blender 5.0 path on this machine. Run from the repo root under py tools/memcap.py --gb N --.
# Usage (repo root): py tools/memcap.py --gb 10 -- bash .tmp/parts-v2/steering-wheel-madtrace-podium/src/run_build.sh [build.py args]
set -u
JOB=.tmp/parts-v2/steering-wheel-madtrace-podium
BL="/c/Program Files/Blender Foundation/Blender 5.0/blender.exe"
TAG=wheel
prev=""
for a in "$@"; do [ "$prev" = "--tag" ] && TAG="$a"; prev="$a"; done
"$BL" --background --factory-startup --python $JOB/src/build.py -- "$@" > $JOB/out/build-$TAG.log 2>&1
echo "exit $?"
grep -E "^  bool|^objects|Error|Traceback|assert|wrote" $JOB/out/build-$TAG.log
py $JOB/src/show_report.py $TAG
