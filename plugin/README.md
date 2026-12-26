# Clayboard

Turn a few photos of an object and one real size into a 3D part in Blender. Claude works out where each photo was taken from, measures
the edges, builds the part, and checks the finished file before you get it. Free and open source.

**You need:** Windows 10 or 11, Python 3.11 or newer, Blender 5.0, and Claude Code with your own Claude subscription. It does not work in
the chat apps, or on macOS or Linux yet.

## Start

1. Run `/clayboard:doctor` once. It checks the PC and offers to set up what is missing.
2. Put photos of your object in a folder, from several sides, and know one real size.
3. Ask for the part.

## Three things to try

- `/clayboard:make a side mirror cover, photos in ./mirror, it is 212 mm wide` builds the part in your ordinary chat and hands you a GLB
  file. A detailed part takes 30 minutes to an hour and a good share of a usage window.
- `/clayboard:lesson the vent came out raised instead of cut in, the depth was read from one photo only` saves what went wrong, so your next
  build reads it.
- `/clayboard:run` has an AI build the small set part that comes with the plugin, then `/clayboard:grade` has blind AI judges score it. It
  tells you what it will use and asks before it starts.

There is no account to make and no server. The set part (`packs/starter-v1`) works as a test on any PC that passes `/clayboard:doctor`.

## What it runs

- **Python scripts from this folder and Blender in the background**, on your PC, to measure photos and build, draw and check the part.
- **Setup:** after your yes, `/clayboard:doctor` makes a private Python folder in `.clayboard` in your user folder and installs numpy, scipy,
  trimesh, pillow, opencv-python, shapely and pytest from the normal Python package site. It does not touch your own Python.
- **Only when you start a benchmark run, a grading or a check of the judges:** Claude Code in the background, on your own sign-in. If
  OpenAI's Codex tool is installed and signed in, it is used as a second judge, and as the builder if you ask for that. You can choose Claude
  alone. `/clayboard:make` starts no other AI.
- There is no full sandbox. The building AI runs commands on your PC inside its own job folder, with blocked commands and a watcher. Do not
  use it on a PC with files you cannot afford to lose.

## What it sends

- Claude sees your photos and instructions, as in any Claude Code chat. So does Codex, if you choose to use it.
- The optional real-parts pack (`real-v1`) downloads its photos from the sellers' own pages when you first run it.
- A lesson leaves your PC only if you say yes. Your browser then opens a public GitHub form with that text in it, and nothing is sent until you
  press submit there. Photos and 3D files are never sent.
- No telemetry, no accounts, no tracking. The full text is in the [privacy page](https://github.com/clayboard/clayboard/blob/main/PRIVACY.md).

Shared lessons are read by a person first and reach other people only inside a new version of the plugin. Nothing is fetched live.

## Help

Run `/clayboard:doctor` first: every problem it finds comes with its fix. For anything else, a question or a safety problem,
[open an issue](https://github.com/clayboard/clayboard/issues). More detail and side-by-side test results are on the
[project page](https://github.com/clayboard/clayboard).

Use photos you took or are allowed to use. If a part copies someone's product, check first whether you may sell it.

## Credit and licence

The way `/clayboard:make` works comes from [Kiln](https://github.com/elithril/blender-kiln) by Nicolas Dolphens. Clayboard is Apache-2.0, and
the parts you make are yours. It is an independent project, not made or endorsed by Anthropic, OpenAI or Kiln's author.
