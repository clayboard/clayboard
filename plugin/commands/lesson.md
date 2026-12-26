---
description: Save a lesson from a build so the next one goes better, and share it if you want to
argument-hint: "[what went wrong and what fixed it]"
---
A lesson is a short text: what went wrong, why, and the rule for next time. It never holds photos, 3D files, names, links or folder paths.

1. Write it from the user's words or from the build just finished. Only a cause you actually found; if the cause is a guess, say "not proven" in it. General enough to help on another part, no product or brand names. Write this as a JSON file in the user's working folder:

```
{"title": "...", "kind": "lesson", "happened": "...", "cause": "...", "rule": "...", "check": "how to notice it next time"}
```

   `kind` is one of `lesson`, `pitfall`, `recipe`, `tool-tip`.

2. Show the text to the user and ask one question with three answers: **save and share it**, **save it on this PC only**, or **no**. Say in one line what sharing means: the text becomes public under CC0 (anyone may use it), posted from their own GitHub account, so other people's builds can learn from it. Then run the first line for "this PC only", the second for "save and share":

```
py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" lesson add FILE
py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" lesson add FILE --share
```

   If it prints `refused:`, say why in plain words, fix the text and show it again. Saved lessons are read by the next `/clayboard:make` on this PC.

3. With `--share` the browser opens GitHub's form with the text already in it. Opening it puts the text in the address that goes to GitHub, so use `--share` only after a clear yes to sharing. It is public only once the user ticks the two boxes and presses the submit button. Never tick or press them for the user. If the command says the text was too long, they paste it. A lesson saved earlier: `lesson share NAME` (`lesson list` shows them), after the same yes.
