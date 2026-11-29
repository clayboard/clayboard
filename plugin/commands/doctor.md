---
description: Check that this PC is ready for the 3D bench (Python, Blender, sign-in, judges) and fix what is missing
argument-hint: "[--quick]"
---
Run this with the Bash tool, with a timeout of 5 minutes, and wait for it (it renders one test picture):

```
py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" doctor $ARGUMENTS
```

When the user wants Astra to build (their words name Astra, Codex, OpenAI or GPT as the builder, or `/clayboard:run` sent them here for it), add `--builder astra` to that command. It adds three must-fix lines: Codex installed and new enough for Astra (0.170 or newer), Codex signed in with a ChatGPT account (an API key would bill per use, so it is refused), and the options the bench passes. A build with Astra counts against that Codex sign-in.

If `py` is not found: tell the user to install Python 3.11 or newer from python.org with "py launcher" ticked, then to run this command again. Stop there.

Then tell the user what it found, in plain words, shortest first:
- Lines marked `[ok]` need one sentence in total ("Python, Blender and your sign-in are fine").
- For each line marked `[!!]` (must be fixed) say what is wrong and read out its fix line. Offer to do the fix when it is one of these:
  - "Claude Code options" failed: the Claude Code on this PC does not know an option the bench passes, so every judge call would fail at once. It is almost always an old Claude Code. Tell the user to run `claude update` themselves in a terminal, then to start Claude Code again and run this command again. Do not work around it by changing the bench.
  - Python parts missing. Ask first, because it downloads from the Python package index (about 350 MB in the bench's own folder, nothing into the system Python). On a yes run `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" setup`, then run doctor again.
- Lines marked `[--]` are optional or come later. The usual one is "Judges: not calibrated yet". Explain: calibration has the judges grade a plain box and the pack's known-good model, to prove they can tell them apart; it uses about 8 judge calls and takes a few minutes. The fix line says on whose sign-in. When it names Codex (Codex is installed and signed in on this PC, so the bench would use it as a second judge), say that half of those calls count against the user's Codex sign-in and ask which they want: both judges, or Claude alone. For Claude alone run `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" panel one-vendor` first. Ask first. On a yes run `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" calibrate --detach`, say it runs in the background, and that `/clayboard:doctor` or "status" shows when it is done.
- When the Judges line says "calibration unfinished", an earlier calibration stopped part way, most often at the subscription's usage limit. Its fix line names `calibrate --resume RUN_ID`. Say what stopped it and that finishing it keeps the pictures and whatever was already graded. Ask first; on a yes run exactly that command with `--detach` added (`py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" calibrate --resume RUN_ID --detach`). Do not start a new `calibrate` in its place. If it stopped at a usage limit that has not reset yet, say so and do not retry. If it says the judges "could not sign in or connect", the judges' own tool was refused before it could answer (this can happen while the sign-in line above still reads fine). Read out the quoted words, which are what that tool said. Tell the user to check that Claude Code answers in an ordinary chat (and to sign in again if it asks) and that the internet works, and offer the resume command only after that. One refused try is enough: do not run it again and again.
- When the Judges line says "a calibration is running now", say that and when it started. Start nothing and resume nothing; `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" status` shows its last lines.

Never install Blender, never change a sign-in and never set or remove an environment variable for the user: say what to do and let them do it. Never print the user's email address or organisation.
