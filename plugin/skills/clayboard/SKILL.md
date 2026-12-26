---
name: clayboard
description: Operate the Clayboard on this PC - check it, run a build of a 3D part from photos, grade it with blind judges, show the scoreboard, export a run. Use when the user asks about the 3D bench, a bench run, "how is the run doing", calibration, exam packs, or wants to share a result.
---
# Clayboard

One program does everything: `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" <command>`. Run it with the Bash tool. It keeps the user's data in `~/.clayboard` (runs, logs, scoreboard, exports) and its own Python environment in `~/.clayboard/venv`.

| The user wants | Command |
|---|---|
| Is this PC ready? | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" doctor` (same as `/clayboard:doctor`) |
| Install the Python parts (asks PyPI; ask the user first) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" setup` |
| Prove the judges (about 8 judge calls; ask first) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" calibrate --detach` |
| What would a run use? | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" run --check` |
| Start a run (after a yes; same as `/clayboard:run`) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" run --detach` |
| Build with Astra instead of Claude ("build with Astra": OpenAI's gpt-6.2-astra on the user's own Codex sign-in; check first, then ask) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" run --check --builder astra`, then `run --detach --builder astra` |
| Is this PC ready for Astra to build? | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" doctor --builder astra` |
| What is running, which runs exist | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" status` |
| Which judges this PC uses, and on whose sign-in | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" panel` |
| Judge with Claude alone (no Codex use; the judges are then checked again) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" panel one-vendor` |
| Use the user's own Claude API key instead of the subscription (ONLY when the user asks for it in their own words; say first that every builder and judge call is then billed per use to that key, and wait for a yes). `own-key off` goes back; without `on` or `off` it only shows the choice | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" own-key on` |
| Grade a run (after a yes) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" grade RUN_ID --detach` |
| Scoreboard page (it opens in the browser by itself; same as `/clayboard:board`) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" board --open` |
| A zip of one run to share | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" export RUN_ID` |
| Build a part from their own photos (not an exam: use `/clayboard:make`, whose tools are these) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" kit` |
| Lessons saved on this PC (`/clayboard:lesson` adds one) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" lesson list` |
| Share a saved lesson (only after a yes: it opens a public form with the text in it) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" lesson share NAME` |
| Test whether one lesson really helps (12 builds at most; ask first) | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" trial new FOLDER --lesson FILE --objects a,b,c,d,e,f`, then `trial verdict FOLDER` |
| Which exam packs are here | `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" packs` |

## Rules

- **Ask before anything that uses the subscription.** `calibrate`, `run` and `grade` call an AI on the user's own Claude sign-in. Say what it uses first (`run --check` prints it for a run) and wait for a yes.
- **Say whose allowance the builder uses.** Claude builds on the user's Claude subscription. When the user asks for Astra to build, the build counts against their own Codex sign-in (a ChatGPT account; Codex signed in with an API key is refused, it would bill per use); `run --check --builder astra` prints that. The judges stay the same either way.
- **Say whose allowance a judge call uses.** On a PC where Codex is installed and signed in, the bench judges with Claude and Codex together, and half of the judge calls count against the user's Codex sign-in. `doctor`, `panel` and `calibrate` print the split. Before the first calibration ask which the user wants; for Claude alone run `panel one-vendor` first. Switching later means the judges are checked again.
- **Jobs go to the background.** Always pass `--detach` to `calibrate`, `run` and `grade`: a build takes up to 45 minutes per part and a tool call does not last that long. Never wait in a loop; answer "is it done" with `status`.
- **A paused job is not a failure.** When the subscription's limit is reached the job stops and says how to continue (`run --resume RUN_ID`, `calibrate --resume RUN_ID`). Say when to try again; do not retry on your own. The same holds when a job says a judge or the builder "could not sign in or connect": read out what the tool said (the words in quotes), have the user check that Claude Code answers in an ordinary chat, and continue with the same command only after that.
- **It never costs money unless the user chooses that.** By default the program refuses to start a job while a Claude API key is set in the shell (it would bill per use). If it refuses for that reason, tell the user which variable to remove, and that they can instead choose to use their own key and be billed per use (`own-key on`). Never remove the variable for them, and never run `own-key on` unless they asked for it in their own words after hearing that it bills.
- **Nothing leaves the PC without a yes.** No command uploads anything by itself. Sharing a lesson opens a GitHub form with that one text in it, and the user presses submit. `export` writes a zip under `~/.clayboard/exports` with the user's name, home folder and PC name removed, without the exam photos and without the judges' comments; sending it is the user's own step.
- **`refused:` is an answer, not an error.** Read the reason to the user in plain words; `doctor` lists the fix for every cause.
- **Do not help the builder.** Never open a run's job folder to "fix" a part, never show a builder the held-out photos or another run's files: the result would stop meaning anything.
- **Do not change the bench.** When a step fails, never edit, replace or work around a file in the plugin folder, the judges' settings or `grader.json` to get past it, and never run its parts by hand with other options. Scores from a changed bench do not count, and the failure you hid is the thing its makers need to hear about. Tell the user exactly what failed (the command and its last lines) and stop there.
- Never print the user's email address or organisation from any tool output.

## Honest limits to tell the user when they matter

- Windows only for now. No sandbox: the building AI works inside its own job folder and is guarded (denied commands, a watcher on what it starts), which lowers the risk but does not remove it.
- Scores compare runs on the same PC with the same calibrated judges. Pictures are rendered by Blender's fast engine, which differs slightly between graphics cards.
- The starter pack has one part. A score on one part is a smoke test, not a ranking.
