---
description: Have an AI build the exam parts from photos (runs in the background on your Claude subscription, or on your Codex sign-in when Astra builds)
argument-hint: "[with Astra] [--pack starter-v1] [--parts all|a,b] | --resume RUN_ID"
disable-model-invocation: true
---
A run uses the user's own Claude subscription, so nothing starts before they say yes.

**Who builds.** Claude builds by default. When the user's words name Astra, Codex, OpenAI or GPT as the builder (for example "build with Astra", "with Astra", "let Astra model it"), replace those words with `--builder astra` in the arguments below; "with Claude" is `--builder claude`. Any other plain words that are not options: leave them out and ask what they meant. Astra is OpenAI's gpt-6.2-astra running in the user's own Codex command-line tool: its build counts against their Codex sign-in (their ChatGPT account), not their Claude subscription; the judges stay on Claude. If `run --check` refuses because Codex is missing, too old or not signed in with a ChatGPT account, read the fix line out and offer `/clayboard:doctor` (it runs `doctor --builder astra` for this); never sign in or install for the user. When the program's own text says the run is "billed per use" to an API key (the user chose that earlier), say exactly that instead of "subscription", here and below.

If the arguments contain `--resume`: say that it continues that run's unfinished parts on the user's subscription (up to 45 minutes per part), ask "Continue it?", and on a yes go to step 3. Anything else: stop.

1. Run with the Bash tool:

```
py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" run --check $ARGUMENTS
```

   If it prints `refused:` read the reason to the user in plain words, say how to fix it (`/clayboard:doctor` shows every fix) and stop.

2. Read the usage note it printed to the user as it is (parts, turns or tool calls, minutes, whose sign-in, weekly cap) and ask: "Start it?" Wait for a yes. Anything else: stop.

3. Start it:

```
py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" run --detach $ARGUMENTS
```

4. Tell the user: it runs in the background and survives closing this window; a part can take up to 45 minutes; the run's name (printed after "Started in the background: run"); and that they can ask "how is the bench run doing" at any time. To answer that later, run `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" status`.

Do not wait for the run in this turn and do not poll it.
