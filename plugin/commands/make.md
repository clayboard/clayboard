---
description: Build a 3D part from your own photos, here in this chat, measured from the photos and checked before you get it
argument-hint: "[what to build] [folder with photos]"
---
Build the part the user describes, in this conversation, yourself. This command starts no other Claude and no job in the background: it is an ordinary chat that uses a few measuring tools on this PC.

**Tools.** `KIT` below means `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" kit`. `KIT` alone lists the tools; `KIT <tool> --help` explains one. If it says the Python parts are missing, offer `/clayboard:doctor` and stop.

**Read first:** `${CLAUDE_PLUGIN_ROOT}/playbook/METHOD.md` and `${CLAUDE_PLUGIN_ROOT}/playbook/LESSONS.md`, then the user's own lessons: `py "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py" lesson list`.

1. **Agree on the job.** You need photos from several sides and at least one real size. Missing: ask once, for exactly what is missing. Ask that the photos are theirs or ones they may use. Work in a new folder in the user's project, `<part>-build/`, and nowhere else.
2. **Say what it takes.** A part often takes 30 minutes to an hour and a good share of a usage window. Say so in one sentence before you start.
3. **Build** following METHOD.md. Hold one photo back at the start and do not measure from it.
4. **Check** following METHOD.md: the exported file, every opening, the held-back photo. At most two fix rounds.
5. **Hand over** the GLB and one picture beside a photo. Name what is measured, what is inferred, and what no photo shows. Name the weakest spot honestly.
6. **Keep what you learned.** If something went wrong and you found the cause, write it up as `/clayboard:lesson` says and ask its one question: save and share it, save it on this PC only, or no. Ask once per build, for the one lesson that would help other people most. Never save or share without a yes.

Leave logos and brand lettering off unless the user asks and says they may use them. Do not open, read or use anything in the exam packs or in `~/.clayboard/runs` and `~/.clayboard/jobs`: those are for measuring, and a look would spoil the scores.
