---
description: Write the scoreboard page for the runs on this PC and open it
---
Run:

```
py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" board --open
```

It prints `Scoreboard: <path to scoreboard.html>` and opens that page in the user's browser by itself; do not open it a second time. If it prints that the page could not be opened, give the user the path to open. Then say in two or three sentences what the page shows: each run's score out of 10, per part, and that a run without a score has not been graded yet (`/clayboard:grade`). Scores are only comparable between runs graded on the same PC with the same calibrated judges.
