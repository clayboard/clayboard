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

2. Show the text to the user and ask: "Save it on this PC?" On a yes:

```
py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" lesson add FILE
```

   If it prints `refused:`, say why in plain words, fix the text and show it again. Saved lessons are read by the next `/clayboard:make` on this PC.

3. Sharing is a separate choice, and the user's own step. Nothing is sent by this command. If they want to share, give them the text it printed and the address it printed: they paste it into the form there. Tell them it becomes public under CC0 (anyone may use it), posted from their own GitHub account. Do not post it for them.
