"""Does one lesson really help? A fair test with its rule fixed before the first build.

`new` makes a folder with two copies of the playbook, alike except for ONE lesson, under shuffled names, and writes the
rule down. The builds and the blind judging happen in ordinary chats. `verdict` reads the scores and applies the rule.

Why two rounds: worked out with 20,000 made-up trials (build luck of 0.5 to 0.8 points), one round of three objects keeps
a lesson that does nothing about 1 time in 4; with the second round it is about 1 in 20. The price is that a small real
gain is often missed. That is the safe way round: a lesson that is not kept stays a candidate or goes.
"""
import hashlib
import json
import pathlib
import random
import re
import shutil

import lessons
import paths

ROUND = 3                   # objects per round; two rounds
GAIN = 0.3                  # the average must rise by at least this much, out of 10
WORST = 1.0                 # and no object may lose by more than this
WINS = {ROUND: 2, 2 * ROUND: 5}
JUDGES = 3
RULE = f"""# Trial rule (written before any build)
- One lesson, {2 * ROUND} objects it did not come from. Each object is built once with playbook 1 and once with playbook 2:
  same words, photos, model, effort and time limit. No second tries.
- The builder gets `jobs/<object>-<1 or 2>/playbook` and is not told that there are two. The key stays closed until the end.
- {JUDGES} judges, each a fresh chat, see the photos and builds A and B, and give each 0 to 10. `sheet.json` says which build
  is A and which is B for each judge. The person or chat that judges never sees `key.json`.
- Round 1 is the first {ROUND} objects. Stop there unless the lesson wins {WINS[ROUND]} of {ROUND} and the average rises by {GAIN}.
- Kept only if, over all {2 * ROUND} objects, it wins at least {WINS[2 * ROUND]}, the average rises by {GAIN} or more, and no object
  loses by more than {WORST}. An object is won when most judges score it higher.
- A build that hands in no usable file scores 0. Write its name (for example "hat-2") under "failed" in `scores.json`.
- `scores.json`: {{"scores": {{"hat": {{"judge1": {{"A": 6.5, "B": 7}}, "judge2": ..., "judge3": ...}}}}, "failed": []}}
"""


class TrialRefused(ValueError):
    pass


def _bullet(path) -> str:
    """The lesson as one playbook line, from a saved lesson or its JSON file."""
    try:
        words = pathlib.Path(path).read_text(encoding="utf-8-sig")
    except (OSError, TypeError) as e:
        raise TrialRefused(f"no such lesson file: {path}") from e
    try:
        if str(path).lower().endswith(".json"):
            words = lessons.text(lessons.check(json.loads(words)))
    except ValueError as e:                                     # LessonRefused is one too
        raise TrialRefused(f"the lesson cannot be used: {e}") from e
    titles, rules = re.findall(r"(?m)^### (.+)$", words), re.findall(r"(?m)^- \*\*Rule for next time:\*\* (.+)$", words)
    if len(titles) != 1 or len(rules) != 1:
        raise TrialRefused(f"the file must hold exactly one lesson (found {len(titles)}); test them one at a time")
    return f"- **{titles[0].rstrip('.')}.** {rules[0]}\n"


def _print(folder) -> str:
    h = hashlib.sha256()
    for f in sorted(pathlib.Path(folder).glob("*.md")):
        h.update(f.name.encode() + b"\0" + f.read_text(encoding="utf-8").encode())      # same on any line ending
    return h.hexdigest()


def new(folder, lesson, objects, playbook=None, rng=None) -> str:
    folder, playbook, rng = pathlib.Path(folder), pathlib.Path(playbook or paths.ROOT / "playbook"), rng or random.SystemRandom()
    if len(objects) != 2 * ROUND or len(set(objects)) != len(objects):
        raise TrialRefused(f"name {2 * ROUND} different objects (the last {ROUND} are only built if round 1 goes well)")
    if not all(re.fullmatch(r"[a-z0-9_]{1,30}", o) for o in objects):
        raise TrialRefused("object names are short words in small letters, digits and _")
    if folder.exists() and any(folder.iterdir()):
        raise TrialRefused(f"{folder} is not empty; a trial starts in a new folder")
    line = _bullet(lesson)
    key = {"with": {}, "sides": {}, "playbook": _print(playbook), "lesson": line}
    for o in objects:
        key["with"][o] = rng.choice("12")
        for n in "12":
            to = folder / "jobs" / f"{o}-{n}" / "playbook"
            shutil.copytree(playbook, to)
            old = (to / "LESSONS.md").read_text(encoding="utf-8").rstrip("\n") + "\n"
            (to / "LESSONS.md").write_text(old + (line if n == key["with"][o] else ""), encoding="utf-8", newline="\n")
        key["sides"][o] = {f"judge{j + 1}": rng.choice(("12", "21")) for j in range(JUDGES)}
    (folder / "RULE.md").write_text(RULE, encoding="utf-8", newline="\n")
    sheet = {o: {j: {"A": f"{o}-{s[0]}", "B": f"{o}-{s[1]}"} for j, s in js.items()} for o, js in key["sides"].items()}
    for name, data in (("key.json", key), ("sheet.json", sheet)):
        (folder / name).write_text(json.dumps(data, indent=1), encoding="utf-8")
    return (f"Trial folder ready: {folder}\nThe rule is in RULE.md. Round 1: {', '.join(objects[:ROUND])} ({2 * ROUND} builds).\n"
            f"Round 2, only if round 1 goes well: {', '.join(objects[ROUND:])}.")


def _load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as e:
        raise TrialRefused(f"no {path.name} in {path.parent}") from e
    except ValueError as e:
        raise TrialRefused(f"{path.name} is not valid JSON ({e})") from e


def _one(obj, key, got, failed) -> tuple[float, float, int]:
    """(average without, average with, judges for the lesson) for one object."""
    won = key["with"][obj]
    if {f"{obj}-1", f"{obj}-2"} <= failed:
        raise TrialRefused(f"both builds of {obj} failed: nothing to compare")
    if set(got) != set(key["sides"][obj]):
        raise TrialRefused(f"{obj} needs scores from exactly {', '.join(key['sides'][obj])}")
    a, b = [], []
    for judge, sides in key["sides"][obj].items():
        pair = got[judge]
        if not isinstance(pair, dict) or set(pair) != {"A", "B"} or \
                not all(type(v) in (int, float) and 0 <= v <= 10 for v in pair.values()):
            raise TrialRefused(f"{obj}, {judge}: A and B each need a score from 0 to 10")
        by = {n: 0 if f"{obj}-{n}" in failed else pair["AB"[sides.index(n)]] for n in "12"}
        b.append(by[won])
        a.append(by["2" if won == "1" else "1"])
    return sum(a) / len(a), sum(b) / len(b), sum(y > x for x, y in zip(a, b))


def verdict(folder) -> str:
    folder = pathlib.Path(folder)
    key, given = _load(folder / "key.json"), _load(folder / "scores.json")
    order, scores = list(key["with"]), given.get("scores") if isinstance(given, dict) else None
    if not isinstance(scores, dict):
        raise TrialRefused('scores.json must hold {"scores": {...}, "failed": []}')
    failed = set(given.get("failed", []))
    unknown = failed - {f"{o}-{n}" for o in order for n in "12"}
    if unknown:
        raise TrialRefused(f"unknown build under failed: {', '.join(sorted(unknown))}")
    n = len(scores)
    if n not in WINS or set(scores) != set(order[:n]):
        raise TrialRefused(f"score all of round 1 ({', '.join(order[:ROUND])}), or all {2 * ROUND} objects; not a part of a round")
    rows = {o: _one(o, key, scores[o], failed) for o in order[:n]}
    first = _passes(list(rows.values())[:ROUND])
    if n == ROUND:
        state = "GO ON: build round 2" if first else "NOT KEPT: stop here"
    else:                                      # a second round nobody earned does not count
        state = "KEPT: it helped" if first and _passes(list(rows.values())) else "NOT KEPT"
    out = [f"**{state}**", "", "| Object | Without | With | Judges for the lesson |", "|---|---|---|---|"]
    out += [f"| {o} | {a:.1f} | {b:.1f} | {v} of {JUDGES} |" for o, (a, b, v) in rows.items()]
    mean = [sum(r[i] for r in rows.values()) / n for i in (0, 1)]
    out += [f"| Average | {mean[0]:.2f} | {mean[1]:.2f} | |", "", f"The lesson: {key['lesson'][2:].strip()}",
            f"Playbook it was tested on: {key['playbook'][:12]}", ""]
    text = "\n".join(out)
    (folder / "RESULT.md").write_text(text, encoding="utf-8", newline="\n")
    return text


def _passes(rows) -> bool:
    wins = sum(v * 2 > JUDGES for _, _, v in rows)
    gains = [b - a for a, b, _ in rows]
    return (wins >= WINS[len(rows)] and sum(gains) / len(gains) >= GAIN - 1e-9
            and (len(rows) == ROUND or min(gains) >= -WORST - 1e-9))
