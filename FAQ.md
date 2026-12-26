# Clayboard: questions people ask

Straight answers, including what Clayboard does not do yet.

## What is it, in one sentence?

A free test you run on your own PC that answers one question: **when an AI has to build a real object in Blender
from pictures and exact sizes, how good is the result?**

## How does it work?

1. **The exam.** A part (today: one wheel spacer) comes with pictures from several angles and its real sizes in
   millimetres.
2. **The build.** Your own Claude Code (or, if you choose, OpenAI's builder through your own Codex) opens Blender
   on your PC and builds the part. It has a fixed budget: by default up to 60 turns (240 tool calls for Codex) and
   45 minutes.
3. **The pictures.** Clayboard renders the finished part the same plain way every time ("clay" renders: no colour,
   no tricks), so judges see shape only.
4. **The judges.** AI judges compare those renders with the exam pictures, **including two views the builder was
   never given** (so copying the pictures it had is not enough). They don't know which AI built it. Four judge
   calls per part; the score out of 10 is their middle value, with faults named from a fixed list. A failed part
   counts 0.
5. **The check on the judges.** Before grading, each PC's judges score a plain box and the exact model the exam
   pictures were made from. The model must beat the box by at least 4 points out of 10, or Clayboard won't
   grade. It's a basic sanity check, not proof the judges are perfect.
6. **The board.** You get a local page with every run. If you want, you export a cleaned zip and send it to the
   public board.

The mesh itself is also measured (separate solids, open edges, triangle count), and the outline is compared with
the hidden views. Those numbers are shown next to the score; they don't change it yet.

## Are the exam pictures real photos?

Not yet. The starter part's pictures are renders of a model made by a script, so the exam has a known right
answer and no photo licence problems. Packs built from real product photos are planned.

## Does Clayboard make the AI better? Does it train Claude?

**No, it doesn't train any model.** Clayboard itself changes no model and has no telemetry. (The AI tools it
runs are a separate question: see "Does anything leave my PC?".)

Clayboard **measures** (the benchmark) and **helps you build** (`/clayboard:make`, with the first lessons). The lessons
in this release are candidates: they fixed real builds, but none has been tested on its own yet. How that test works, and what has
been tried and dropped, is in [the trials record](docs/LESSON-TESTS.md).

## How do AI companies normally make 3D get better? How is this different?

| | How the big AI labs improve a model | What Clayboard is building toward |
|---|---|---|
| What changes | The model itself (its "weights"), by training on huge amounts of data | A **playbook** the AI reads before a job: short lessons, step-by-step methods, small helper scripts |
| Where the data comes from | Public data, licensed data, and (if you allow it) your chats. Anthropic uses Free, Pro and Max chats and Claude Code sessions for training **only if you turn that setting on** (since Aug 2025) | Only the runs and builds you choose to share |
| How long until you benefit | The next model release, often months | The next run |
| Can you see what changed? | No | Yes: every lesson is plain text you can read |
| Is it proven to help? | The lab tests it internally | Not yet. The rule: a lesson is marked proven only if runs **with** it beat runs **without** it on parts nobody wrote lessons from, by more than normal run-to-run variation. Lessons that don't help are dropped, with the reason kept. Until then it says "candidate" |
| Works with which AI | That lab's model | Any builder: the same playbook can be tested on Claude, GPT or the next model |

**Is it better than lab training?** It does a different job. Training raises what a model *can* do. A playbook
helps a model use what it already can do, on a specific kind of work, right now. A good player still plays better
with a good coach and a good playbook. Clayboard is the coach and the scoreboard; the labs build the player.

## What's different from other 3D AI benchmarks?

There are good ones; serious people should read them:

| | What it tests | Graded by | Runs where |
|---|---|---|---|
| [BlenderWorld](https://arxiv.org/abs/2610.23986) (2026) | 223 Blender tasks: products, rooms, vehicles, characters | AI judge + rubric checks; 83% agreement with humans | Researchers' servers; paper results |
| [Frontier3DBench](https://arxiv.org/abs/2611.09017) (2026) | 145 tasks: objects, scenes, Unreal worlds | Scene checks, image similarity, blind AI judge | Researchers' containers; paper results |
| [3DCodeBench](https://arxiv.org/abs/2606.01057) (2026) | Procedural objects written as Blender code | Distance to a true mesh, image similarity, human-vote arena | Researchers' setup; public arena |
| [MC-Bench](https://mcbench.ai) | Minecraft builds from prompts | Public votes, blind | Website |
| [3D Arena](https://huggingface.co/spaces/3d-arena/3d-arena) | Image-to-3D generators (Meshy, TRELLIS, Hunyuan3D...) | Public votes, blind | Website |

Where Clayboard is different:

- **You run it yourself.** On your PC, your Blender, your own subscription. You don't have to trust our numbers:
  you can rerun the same exam and see.
- **Real-object work, not "make something nice".** Exact millimetre sizes and an engineering-style part, judged
  against views the builder never saw (so it can't just copy the pictures it was given).
- **The judges are tested on every PC before they grade.**
- **Open:** code, exam pack and scoring are public. Free.

Where the research benchmarks are **ahead today**: they have hundreds of tasks; Clayboard has one exam part. For a
broad ranking of models right now, read BlenderWorld and Frontier3DBench. Clayboard's aim is different: a test
anyone can rerun at home, and over time, proof of which building methods actually help.

## Why should I trust a score?

You shouldn't trust one score, and Clayboard says so on the page. One part ranks nothing. What makes a score
worth something:

- The judges are blind to which AI built it, and see views the builder was never given. If the builder goes
  looking for those views on the PC, the log scan catches it and that part is thrown out.
- The judges must pass the box-vs-model check on that PC first.
- On the public board, **Community** runs (sent in, not re-checked) and **Verified** runs (re-graded by the
  maintainer) are two separate lists, never ranked together. A score without its 3D file is listed, never ranked.
- Every submitted run's zip, with its 3D file, sits in the public results repository for anyone to open.

The judges are AI, not people. That is the honest weak spot; it's why the box check exists and why the 3D files
are public.

We also check the judges against a person. On 30 November 2026 the maintainer scored 18 parts blind, the same
way the judges do. The judges put the parts in a similar order (rank correlation 0.63) but scored about 1.3
points lower on average. Reading the disagreements turned up one real judge mistake: judges never saw the
brief, so a part asked for as one piece of a set was marked down for the missing rest of the set. Judges are
now told what was asked for. Where the judges were stricter on real flaws (for example a hood with shallow
vents), they were left as they are. One person's ratings are a small check, not a proof.

## Does anything leave my PC?

Clayboard itself has no telemetry and uploads nothing by itself. Four things do go out, and you should know them:

- **The AI tools.** Claude Code (and Codex, if you use it) send the exam pictures, the renders and the
  instructions to Anthropic (or OpenAI), the same as any use of those tools. Their own privacy settings apply,
  including whether that data may be used for training.
- **Setup** downloads Python packages once (numpy, trimesh and a few others) from the normal Python package site.
- **A lesson you choose to share.** After your yes, your browser opens a public GitHub form with that one text in it.
  It is public once you press the submit button there.
- **Your runs** leave only if you export one and send it yourself. The export removes your user name and home
  folder, and your PC name from the text files, and leaves out the exam pictures and the judges' written
  comments. It's saved as a zip on your PC: open it and check it before you send it.

## Does it cost money?

Not by default. It runs on your Claude subscription and counts against your normal limits (3 runs a week by
default). If Codex is installed, half the judge calls use your ChatGPT sign-in instead. It refuses to start if an API key is in your shell, so nobody is billed by surprise. You can
choose to use your own API key instead (`own-key on`); then it bills that key per use. Anthropic's rules say Pro
and Max limits assume ordinary, individual use, so for heavy use the API key is the right choice.

## Is it safe?

Mostly, not fully: the building AI runs commands on your PC. It works in its own job folder, with blocked
commands and a watcher on what it starts, but there is no full sandbox yet. Don't run it on a PC with files you
can't afford to lose.

## Is it made by Anthropic?

No. It's an independent open-source project. It runs Claude Code; it isn't made or endorsed by Anthropic.

## Why does it exist?

It came out of building 3D car parts with AI and needing a fair way to tell whether a model, a prompt or a
method actually made the parts better, instead of guessing from one nice-looking render.

## What's missing right now?

- One exam part (more packs, including real photos, planned)
- Windows only; Blender 5.0 exactly
- AI judges, not people
- Scores from two different PCs aren't strictly comparable yet
- Proof that the lessons help: they are in this release as candidates, clearly marked
