---
description: Have blind judges grade a finished run (4 judge calls per part plus 4 for the control check)
argument-hint: "RUN_ID"
disable-model-invocation: true
---
If no run name was given, run `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" status`, show the runs and ask which one. A run can be graded when its parts say "done".

Tell the user in one sentence what grading uses: 4 judge calls per part, plus 4 for the control check, on their Claude subscription (or billed per use to their own API key, when `own-key` shows it is on and a key is set). Ask: "Start grading?" Wait for a yes. Anything else: stop. On a yes:

```
py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" grade $ARGUMENTS --detach
```

If it prints `refused:` with "not calibrated", explain that the judges must first be proven on this PC and offer `/clayboard:doctor`, which leads through it. Any other refusal: read out the reason and stop.

Otherwise say it runs in the background (a few minutes per part) and that `/clayboard:board` shows the result when it is done. Do not wait for it in this turn.
