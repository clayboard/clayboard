# Clayboard: build real 3D parts from photos with AI, and measure how good they are

Two things in one free, open-source Claude Code plugin:

- **Make.** `/clayboard:make` turns your photos and one real size into a 3D part in Blender. Claude measures the
  photos instead of guessing, and checks the finished file before you get it.
- **Measure.** The benchmark: **how well can an AI build a real 3D part from pictures and exact sizes?**

Lessons from builds are plain text anyone can read, use and add to, so everyone's next part starts from what others
already found out.

**Credit: the way `/clayboard:make` works comes from [Kiln](https://github.com/elithril/blender-kiln) by Nicolas Dolphens**, a free, open-source (MIT)
Blender skill for Claude. If you like what this does, go and star Kiln.

The benchmark gives an AI coding agent (Claude Code, or OpenAI's
Codex if you choose) a few reference pictures and the part's real sizes in millimetres, lets it build the part
in Blender on your PC, then has blind AI judges grade the result against views the builder never saw. You get a score out of 10 per part and a
page that shows every run.

It runs on your own PC and your own Claude subscription. It is free. Clayboard itself has no telemetry and uploads
nothing; see [the FAQ](FAQ.md) for exactly what the AI tools send.

> First public version. Windows only.

```
claude plugin marketplace add clayboard/clayboard
claude plugin install clayboard@clayboard
```

Then in Claude Code: `/clayboard:doctor` once, and `/clayboard:make` to build a part. For the benchmark: `/clayboard:run`, `/clayboard:grade`. Details below.

## The same prompt, with and without Clayboard

Three museum pieces, each built twice from the same words, the same photos and the same 60 minute limit, by Claude Opus 5.6 on
medium effort. One try each, nothing picked or repaired afterwards. Three blind AI judges scored every pair without knowing
which was which; one view in each comparison comes from a photo that neither builder was given.

| Object | Without | With | The judges |
|---|---|---|---|
| Knight's helmet, about 1490-1500 | 5.3 | **7.0** | with Clayboard, clearly (3 of 3) |
| Jewelled tower clock, about 1913 | 6.3 | **6.8** | with Clayboard, slightly (3 of 3) |
| Bronze cat, 1150-1200 | **6.7** | 6.2 | without Clayboard, slightly (3 of 3) |

Scores are out of 10. So it won two and lost one. Three objects with one try each are examples, not proof, and the builds with
Clayboard took 1 to 12 minutes longer. None of the six would pass for the real thing yet.

![The helmet: photo, without, with](docs/compare/helmet.jpg)

**The reflection test.** The same two helmets as black mirrors in a black room full of white dots (`dots`, one of the tools
`/clayboard:make` uses). Calm rows mean a clean surface; dots that smear or zigzag show dents and ripples you would
miss in a normal picture. Seen from the front, the reflection strays 1.6 degrees without Clayboard and 0.8 with it.

![The reflection test on both helmets](docs/compare/dots.jpg)

![The clock: photo, without, with](docs/compare/clock.jpg)

![The cat: photo, without, with](docs/compare/cat.jpg)

Photos: The Cleveland Museum of Art, Open Access (CC0):
[helmet](https://www.clevelandart.org/art/2014.393), [clock](https://www.clevelandart.org/art/1966.477),
[cat](https://www.clevelandart.org/art/1948.308). The museum has nothing to do with Clayboard.

## What you need

- Windows 10 or 11, 16 GB of memory (4 GB free while it runs), 5 GB of free disk space
- [Python](https://www.python.org/downloads/) 3.11 or newer (keep "py launcher" ticked in the installer)
- [Blender](https://www.blender.org/download/) 5.0 (exactly this version: the judges score pictures, and Blender
  versions draw them slightly differently)
- [Claude Code](https://claude.com/claude-code), signed in with a Claude Pro or Max subscription (an API key works only if you choose it, see below).
  It must be a recent one: if you installed it a while ago, run `claude update` first. `/clayboard:doctor` checks
  that it knows every option the bench passes to it.

## Install

In a terminal:

```
claude plugin marketplace add clayboard/clayboard
```

```
claude plugin install clayboard@clayboard
```

Then start Claude Code (a new session: one that was already open before the install does not have the
commands yet) and type:

```
/clayboard:doctor
```

`doctor` checks the PC and leads you through what is missing: the bench's own Python parts (one download, kept in
its own folder), and a one-time check of the judges.

## Use

| Type | What happens |
|---|---|
| `/clayboard:doctor` | Checks this PC. Every problem comes with its fix. |
| `/clayboard:make` | Builds a part from your photos, here in the chat. |
| `/clayboard:lesson` | Keeps what went wrong and what fixed it, so your next build starts smarter. |
| `/clayboard:run` | Tells you what a run uses, asks, then builds in the background. |
| `/clayboard:grade` | Blind judges grade a finished run. |
| `/clayboard:board` | Opens the scoreboard page. |

A build or a check of the judges runs in the background. To see how it is doing, ask Claude ("how is the bench
run doing?"): it shows the job's last lines (the `status` command). You can ask for other things the same way
("export my last run").

## Make a part

Put photos of the part in a folder, from several sides, and know at least one real size. Then:

```
/clayboard:make a side mirror cover, photos in ./mirror, it is 212 mm wide
```

It works in your ordinary Claude Code chat: no second Claude is started in the background. It solves where each photo was taken from,
measures the edges in 3D, builds the surfaces from those numbers, then checks the exported file, each opening, and one
photo it kept aside. Expect 30 minutes to an hour for a detailed part, and a good share of a usage window. The method
is in [`METHOD.md`](plugin/playbook/METHOD.md).

Use photos you took or are allowed to use. If the part copies someone's product, selling it is a question for you to
check first: designs and brand names can be protected.

## Lessons: how it gets better for everyone

[`LESSONS.md`](plugin/playbook/LESSONS.md) is what builds have taught so far. `/clayboard:lesson` adds yours on your own
PC. Sharing is a separate step you take yourself, with the
[lesson form](https://github.com/clayboard/clayboard/issues/new?template=lesson.yml): text only, no photos, no 3D
files. Shared lessons are CC0 (anyone may use them), are read by a person before they are added, and are never run
as code. They improve the instructions an AI reads; Clayboard trains no model with them.

These lessons are **not proven yet**. They helped on the parts they came from. Each still has to beat runs without it.

## What it uses of your subscription

Everything runs through your own Claude sign-in, the same way your own use of Claude Code does, and counts
against the same limits.

One exception, and you choose it: if the Codex command-line tool is installed and signed in on your PC, the bench
uses it as a second judge, and half of the judge calls then count against your Codex sign-in. `/clayboard:doctor`
says so before the first call. To judge with Claude alone, tell Claude "judge with Claude alone" (it runs
`panel one-vendor`).

You can also choose who builds. Claude builds by default; tell Claude "build with Astra" and OpenAI's
gpt-6.2-astra builds the parts instead, through the Codex command-line tool on your PC. That build counts against
your own Codex sign-in (your ChatGPT account), not your Claude subscription, and the judges stay the same.
`/clayboard:doctor` checks that Codex is installed, new enough (0.170 or newer) and signed in with a ChatGPT
account; a Codex signed in with an API key is not used, because it would bill per use.

| Step | Use |
|---|---|
| Making a part (`/clayboard:make`) | an ordinary, long chat |
| Checking the judges (once per PC) | about 8 judge calls |
| Building one part | up to 60 turns and 45 minutes of the builder model |
| Grading a run | 4 judge calls per part, plus 4 for a control check |

A run is capped (3 runs a week by default; you can change the numbers in `settings.json` in the `.clayboard` folder
in your user folder). `/clayboard:run` shows the figures for your run before it starts. When your limit is reached, the job pauses and can be continued later.

**It never costs money unless you choose that.** By default the bench stops while a Claude API key is set in your
shell, because the AI tool would then bill per use, and nobody should be billed by surprise. It never turns on or
buys extra paid usage. An OpenAI key you keep for other programs is fine: the bench never hands it to an AI tool. A
Codex that is signed in with an API key is not used as a judge.

**Your own Claude API key is your choice.** If you would rather pay per use with your own key than use a
subscription, tell Claude "use my own API key for the bench" (it runs `own-key on`, which writes
`"use_my_api_key": true` to `settings.json`). From then on Claude Code is given your key and every builder and judge
call is billed to it. `own-key off` goes back to the default.

**Anthropic's rules are yours to follow.** Clayboard runs your own, unmodified Claude Code on your own PC. It never
sees, stores or passes on your Claude sign-in. Anthropic's
[Legal and compliance page](https://code.claude.com/docs/en/legal-and-compliance) says Pro and Max usage limits
"assume ordinary, individual usage". A few runs a week fits that. If you plan to run the bench a lot, or for anyone
other than yourself, use your own API key (`own-key on`). That is the sign-in Anthropic names for this kind of work.
Clayboard is an independent project and is not made by or endorsed by Anthropic.

## What stays on your PC

Everything. Runs, pictures, logs and scores live in `.clayboard` in your user folder. No command uploads
anything. If you want to share a result, `export` writes a zip with your user name, home folder and PC name
removed, without the exam photos and without the judges' comments. Sending it is your own step.
To put it on the public [results board](https://clayboard.github.io/clayboard-results/), open a pull
request that adds the zip to `runs/` in [clayboard-results](https://github.com/clayboard/clayboard-results).

## Honest limits

- **Windows only.** macOS and Linux come later.
- **No sandbox yet.** The building AI runs commands on your PC. It works inside its own job folder and is guarded
  (blocked commands, a watcher on the programs it starts), which lowers the risk but does not remove it. Do not run
  it on a PC with files you cannot afford to lose.
- **Scores are local.** Compare runs graded on the same PC with the same judges. Pictures are rendered with
  Blender's fast engine, which differs slightly between graphics cards.
- **Two packs.** `starter-v1` is one simple wheel spacer: it shows that everything works on your PC.
  `real-v1` is the real test: five real aftermarket car parts (a two-piece mesh wheel, a front bumper, a vented
  carbon hood, a widebody kit and a canard) built from the sellers' product photos. Run it with
  `/clayboard:run --pack real-v1`; the first run downloads its 52 photos and checks each one's fingerprint.
- **The judges are AI too.** They are checked on every PC (a plain box must score far below the known-good
  model), but they are not people.

## When something is off

`/clayboard:doctor` is the place to look: every problem it finds comes with its fix. Three cases worth knowing:

- **A judge tool is gone** (uninstalled, or your PC no longer finds it). Jobs stop and name the tool. They never
  switch judges quietly, because scores from two different sets of judges cannot be compared. To switch on
  purpose, tell Claude "judge with Claude alone" (it runs `panel one-vendor`, which writes `"panel": "one-vendor"`
  to `settings.json`); the judges are then checked again (about 8 calls).
- **`settings.json` or the judge file is damaged.** Every command says so and names the file. Correct it or
  delete it; nothing is overwritten for you.
- **The bench's own Python folder is broken** (for example after a Python update). `/clayboard:doctor` notices
  and offers to set it up again.

## Remove it

```
claude plugin uninstall clayboard@clayboard
```

```
claude plugin marketplace remove clayboard
```

Your runs stay in `.clayboard` in your user folder until you delete that folder.

## Licence

Apache License 2.0, see `LICENSE`. The lessons (`plugin/playbook/LESSONS.md`) are CC0. The parts you make are yours; Clayboard claims
nothing on them. The scripts that run inside Blender or beside it (`plugin/clayboard/blender/`,
`plugin/clayboard/method_scripts/` and `plugin/clayboard/photo_kit/`) may also be used under the GNU GPL, version 3 or later. The starter exam pack
(`plugin/packs/starter-v1/`) was made entirely by this project's own scripts and is CC0. The real-parts pack
(`plugin/packs/real-v1/`) ships only links and fingerprints (CC0): its photos stay their owners' and are never
copied into this repository. If a seller changes a picture, the fingerprint check refuses it.

## Credit

[Kiln](https://github.com/elithril/blender-kiln) by Nicolas Dolphens is where the way of working behind `/clayboard:make` comes from: build in
rounds, let someone fresh look, measure the exported file. The first lessons were learned on parts built with Kiln.
The measuring tools here are our own; no Kiln code is in this repository. Clayboard is not made or endorsed by Kiln's
author.
