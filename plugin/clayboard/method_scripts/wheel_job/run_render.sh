#!/usr/bin/env bash
# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job.
# WHEEL-SPECIFIC: JOB is hard-coded to the wheel's .tmp job; set it to your job dir. Renders, then builds a sheet.
# Usage (repo root): py tools/memcap.py --gb 10 -- bash .tmp/parts-v2/steering-wheel-madtrace-podium/src/run_render.sh <tag> <mode> <views,comma> [res] [cols] [cell]
set -u
JOB=.tmp/parts-v2/steering-wheel-madtrace-podium
BL="/c/Program Files/Blender Foundation/Blender 5.0/blender.exe"
TAG=$1; MODE=$2; VIEWS=$3; RES=${4:-1400}; COLS=${5:-3}; CELL=${6:-700}
"$BL" --background --factory-startup --python $JOB/src/render.py -- --tag $TAG --mode $MODE --views $VIEWS --res $RES > $JOB/out/render-$TAG.log 2>&1
echo "exit $?"
grep -E "cycles device|Error|Traceback|gpu setup" $JOB/out/render-$TAG.log
imgs=""
for v in ${VIEWS//,/ }; do imgs="$imgs renders/$TAG-$MODE-$v.png"; done
py $JOB/src/sheet.py renders/_sheet-$TAG-$MODE-${VIEWS%%,*}.png $COLS $CELL $imgs
