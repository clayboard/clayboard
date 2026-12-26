# Clayboard: a free Claude Code plugin that turns photos into a 3D model in Blender

Clayboard helps Claude with 3D modeling from photos. Give it a few photos of an object and one real size. It has Claude work out where each photo was taken from,
measure the edges, build the part in Blender, and check the finished file before you get it.

![A knight's helmet: the museum photo, built without Clayboard, built with Clayboard](docs/compare/helmet.jpg)

*Same words, same photos, same model, one try each. Three blind AI judges: 5.3 without, 7.0 with. This is one of its best results. Over
all 12 comparisons so far it won six, tied two and lost four, and on the hardest objects it lost more often than it won:
[the first three](#the-same-prompt-with-and-without-clayboard), [three built by OpenAI's Astra](#the-same-test-with-another-ai-astra),
[six on harder objects](#harder-objects-a-face-a-motorcycle-and-a-t-rex-skull).*

```
claude plugin marketplace add clayboard/clayboard
```

```
claude plugin install clayboard@clayboard
```

Open a new Claude Code session, run `/clayboard:doctor` once, then:

```
/clayboard:make a side mirror cover, photos in ./mirror, it is 212 mm wide
```

Free and open source. Windows only for now, with Blender 5.0 and your own Claude subscription. A detailed part takes
30 minutes to an hour and a good share of a usage window.

**Credit: the way `/clayboard:make` works comes from [Kiln](https://github.com/elithril/blender-kiln) by Nicolas Dolphens**,
a free, open-source (MIT) Blender skill for Claude. If you like what this does, go and star Kiln.

## What is in it

- **Make** builds a part from your photos, in your ordinary Claude Code chat.
- **The reflection test** turns the part into a black mirror in a room of white dots, so dents and ripples show up that a
  normal picture hides.
- **Lessons** are short notes on what went wrong and what fixed it. Share one with a press of a button, and after it is
  checked it can help everyone's next build. Yours stay on your PC unless you say yes.
- **The benchmark** has an AI build set parts from pictures and exact sizes, then blind AI judges score them out of 10.

## Clayboard or Kiln?

Kiln does more: it also builds from a written description, animates characters, and has a local page for viewing and
fixing models. It publishes its own measurements too. Clayboard is narrower. It is for single objects where the size and
the surface matter. It adds the dot reflection test, shared lessons, and a benchmark you can run on your own PC. We have
not tested the two against each other.

## Help make it better

The most useful thing you can send is what went wrong in a build. When a build taught something, Claude asks whether to
share it. Say yes and the form opens already filled in. You read it and press submit. Text only: photos and 3D files are never sent.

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

**The prompt, word for word.** Both helmet builders got exactly this. The clock and the cat had the same text with their own
description and size.

```text
Build this object as a 3D model in Blender from the photos: a visored sallet: a knight's steel helmet from about 1490-1500, with a movable visor.

- Photos: `photos/` (all of the same object, in different lighting). Real size: 21 x 25 x 42 cm overall (height x width x front-to-back depth).
- Make it as close to the real object as you can: overall shape, proportions, every visible piece, the openings, the fine detail, and the materials.
- Hand in `out/model.glb`: metres, glTF Y-up, front facing +Z, standing on y = 0. Give each material a sensible colour, metalness and roughness. Do not paste the photos on as textures. Under 60 MB.
- You have one go, at most 60 minutes. Nobody can answer questions, so decide yourself.
- Build it yourself with scripts. Do not download models or use an AI 3D generator.
```

Both also got the same short working rules, such as where to work and which programs to use. The only difference: one builder
was also given Clayboard's instructions and measuring tools.

**The reflection test.** The same two helmets as black mirrors in a black room full of white dots (`dots`, one of the tools
`/clayboard:make` uses). Calm rows mean a clean surface; dots that smear or zigzag show dents and ripples you would
miss in a normal picture. Seen from the front, the reflection strays 1.6 degrees without Clayboard and 0.8 with it.

![The reflection test on both helmets](docs/compare/dots.jpg)

![The clock: photo, without, with](docs/compare/clock.jpg)

![The cat: photo, without, with](docs/compare/cat.jpg)

Photos: The Cleveland Museum of Art, Open Access (CC0):
[helmet](https://www.clevelandart.org/art/2014.393), [clock](https://www.clevelandart.org/art/1966.477),
[cat](https://www.clevelandart.org/art/1948.308). The museum has nothing to do with Clayboard.

## The same test with another AI: Astra

Does it only help Claude? We gave OpenAI's gpt-6.3-astra (low effort, in the Codex command-line tool) three other museum pieces, each
built twice: once with the job and the photos alone, once with Clayboard's instructions and measuring tools added. The rules were the
same as above: one try each, 60 minutes at most, nothing repaired, three blind AI judges, one view from a photo neither builder was given.

| Object | Astra alone | Astra with Clayboard | The judges |
|---|---|---|---|
| Porcelain hen, about 1755 | 3.7 | **5.7** | with Clayboard, clearly (3 of 3) |
| Gilded incense burner, 1150-1175 | 6.3 | **6.7** | with Clayboard, slightly (3 of 3) |
| Silver raft cup, 1300s-1400s | 5.0 | 5.0 | a tie (2 of 3 slightly preferred Astra alone) |

So two wins and a tie. The builds with Clayboard used about half as many tokens again and took 49 minutes in total instead of 33. It did not
make everything better: the hen's eye got lost, and the burner has black strips the real one does not. These are different objects
and different judging rounds from the Claude test above, so do not compare the scores of the two tables.

For this test we handed Astra the instructions ourselves. `/clayboard:make` is a Claude Code command and does not run in Codex.

![The hen: photo, Astra alone, Astra with Clayboard](docs/compare/astra-hen.jpg)

![The incense burner: photo, Astra alone, Astra with Clayboard](docs/compare/astra-burner.jpg)

![The raft cup: photo, Astra alone, Astra with Clayboard](docs/compare/astra-raft.jpg)

Photos: The Cleveland Museum of Art, Open Access (CC0):
[hen](https://www.clevelandart.org/art/1984.58), [incense burner](https://www.clevelandart.org/art/1926.555),
[raft cup](https://www.clevelandart.org/art/1977.7).

## Harder objects: a face, a motorcycle and a T. rex skull

The first objects were kind to both sides, so we picked three that are hard to model: the painted bust of Nefertiti, a Brough Superior
SS100 motorcycle, and the skull of the T. rex called Sue. Each was built with and without Clayboard, first by Claude Opus 5.6 and then by
Claude Sonnet 5.6, both on medium effort. One try each, 90 minutes at most, nothing repaired, three new blind AI judges per round, one view from
a photo no builder was given.

| Object | Model | Without | With | The judges |
|---|---|---|---|---|
| Nefertiti bust | Opus 5.6 | 5.7 | **7.2** | with Clayboard, clearly (3 of 3) |
| Motorcycle | Opus 5.6 | 7.0 | 7.0 | a tie (2 of 3 slightly preferred Clayboard) |
| T. rex skull | Opus 5.6 | **6.0** | 5.8 | without Clayboard, slightly (2 of 3) |
| Nefertiti bust | Sonnet 5.6 | **6.3** | 5.0 | without Clayboard, clearly (3 of 3) |
| Motorcycle | Sonnet 5.6 | **6.3** | 5.7 | without Clayboard (3 of 3) |
| T. rex skull | Sonnet 5.6 | 4.7 | **5.3** | with Clayboard (3 of 3) |

So two wins, one tie and three losses. The same bust was a clear win with one model and a clear loss with the other, which shows how much
a single try can swing. On these objects we cannot say that Clayboard makes a model look better. The three Opus builds with Clayboard
also made more rounds of fixes than its own instructions allow.

"Without" does not mean a completely bare Claude. All twelve builders, on both sides, started with the general work notes on our PC, which
include a few one-line reminders about 3D modeling. We went through what each one did: none of them opened any further modeling notes or
skills beyond what its side was given. Claude with no notes at all may do worse than the "without" column. The helmet,
clock and cat builders above had the same notes.

**The prompt, word for word**, here for the motorcycle:

```text
Build this motorcycle as a 3D model in Blender: a Brough Superior SS100. The photos are in `photos/`, all of the same bike (ignore the stand and the room; stand it upright on its wheels). The wheelbase is 1540 mm.

Make it look as much like the real one as you can. Save it as `out/model.glb`, in metres, Y up, front facing +Z, standing on y = 0 (skull: upper jaw level).
```

**Opus 5.6**

![Nefertiti bust, Opus 5.6: photo, without, with](docs/compare/hard-opus-bust.jpg)

![Motorcycle, Opus 5.6: photo, without, with](docs/compare/hard-opus-motorcycle.jpg)

![T. rex skull, Opus 5.6: photo, without, with](docs/compare/hard-opus-skull.jpg)

**Sonnet 5.6**

![Nefertiti bust, Sonnet 5.6: photo, without, with](docs/compare/hard-sonnet-bust.jpg)

![Motorcycle, Sonnet 5.6: photo, without, with](docs/compare/hard-sonnet-motorcycle.jpg)

![T. rex skull, Sonnet 5.6: photo, without, with](docs/compare/hard-sonnet-skull.jpg)

Photos, from Wikimedia Commons, cropped and placed beside our models. Bust: Philip Pikart and Magnus Manske, both
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/), so the two bust pictures are shared under that licence too. Motorcycle: Thesupermat,
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), and the same goes for the two motorcycle pictures. Skull: James St. John,
[CC BY 2.0](https://creativecommons.org/licenses/by/2.0/). None of them, nor the museums or makers, has anything to do with Clayboard.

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

1. A build goes wrong and Claude finds out why. It writes that down in a few lines, and your next build reads them.
2. If you say yes to sharing, your browser opens a [public form](https://github.com/clayboard/clayboard/issues/new?template=lesson.yml)
   with the text in it. It goes out from your own GitHub account when you press submit, under CC0 (anyone may use it).
3. A person reads it. It is never run as code, and Clayboard trains no model with it.
4. If it is useful, it goes into [`LESSONS.md`](plugin/playbook/LESSONS.md), marked as a candidate, and everyone gets it with
   the next update.
5. It counts as proven only after [a fair test with and without it](docs/LESSON-TESTS.md). None has passed that yet, and eight we tried
   together made builds worse, so they were dropped.

**Get the newest lessons.** Claude Code does not update plugins like this one by itself unless you turn that on. Type
`/plugin`, open Marketplaces, pick clayboard and turn on auto-update. Or update by hand:

```
claude plugin marketplace update clayboard
```

```
claude plugin update clayboard@clayboard
```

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

Everything Clayboard makes. Claude still sees your photos, as in any Claude chat; see [the FAQ](FAQ.md) and the
[privacy page](PRIVACY.md) for what is sent. Clayboard has no telemetry. Runs, pictures, logs and scores live in `.clayboard` in your user folder. No command uploads
anything by itself; a lesson goes out only after your yes. If you want to share a result, `export` writes a zip with your user name, home folder and PC name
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
