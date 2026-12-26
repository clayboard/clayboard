"""A trial tests one lesson, hides which build had it, and applies the rule that was fixed before the builds."""
import json
import random

import cli
import lessons
import paths
import pytest
import trial

OBJ = ["hat", "jug", "bell", "shoe", "lamp", "drum"]
CARD = {"title": "Check the rim", "kind": "lesson", "happened": "x", "cause": "y", "rule": "Look at the rim twice.", "check": ""}


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "l.json"
    f.write_text(json.dumps(CARD), encoding="utf-8")
    trial.new(tmp_path / "t", f, OBJ, rng=random.Random(3))
    return tmp_path / "t"


def score(folder, gains, failed=(), base=6.0, votes=3):
    """Write scores where the build WITH the lesson gets base + gain from `votes` judges, and base - 0.1 from the others."""
    key, sheet, out = (json.loads((folder / n).read_text()) for n in ("key.json", "sheet.json")), None, {}
    key, sheet = key
    for o, g in zip(OBJ, gains):
        out[o] = {}
        for i, (j, ab) in enumerate(sheet[o].items()):
            good = f"{o}-{key['with'][o]}"
            out[o][j] = {s: (base + g if i < votes else base - .1) if ab[s] == good else base for s in "AB"}
    (folder / "scores.json").write_text(json.dumps({"scores": out, "failed": list(failed)}), encoding="utf-8")
    return key


def test_the_two_playbooks_differ_by_exactly_the_one_lesson(folder):
    key = json.loads((folder / "key.json").read_text())
    for o in OBJ:
        w = key["with"][o]
        a, b = (folder / "jobs" / f"{o}-{n}" / "playbook" for n in (w, "2" if w == "1" else "1"))
        assert (a / "METHOD.md").read_bytes() == (b / "METHOD.md").read_bytes()
        assert (a / "LESSONS.md").read_bytes() == (b / "LESSONS.md").read_bytes() + b"- **Check the rim.** Look at the rim twice.\n"
    assert set(key["with"].values()) == {"1", "2"}
    assert "with" not in (folder / "sheet.json").read_text() and "written before any build" in (folder / "RULE.md").read_text()


@pytest.mark.parametrize("gains, state", [
    ([1, 1, 1], "GO ON"), ([1, 1, -.4], "GO ON"), ([2, -.1, -.1], "NOT KEPT"), ([.2, .2, .2], "NOT KEPT"),
    ([1] * 6, "KEPT: it helped"), ([1, 1, 1, 1, 1, -.9], "KEPT: it helped"), ([2, 2, 2, 2, 2, -1.1], "NOT KEPT"),
    ([1, 1, 1, 1, -.1, -.1], "NOT KEPT"), ([.3] * 6, "KEPT: it helped"), ([.2] * 6, "NOT KEPT"),
    ([-.1, -.1, 3, 3, 3, 3], "NOT KEPT")])
def test_the_rule(folder, gains, state):
    score(folder, gains)
    assert trial.verdict(folder).startswith(f"**{state}") and (folder / "RESULT.md").exists()


def test_two_of_three_judges_win_an_object_and_one_does_not(folder):
    score(folder, [1, 1, 1], votes=2)
    assert "GO ON" in trial.verdict(folder)
    score(folder, [3, 3, 3], votes=1)
    assert "NOT KEPT" in trial.verdict(folder)


def test_a_failed_build_counts_as_zero_whatever_the_judges_wrote(folder):
    key = score(folder, [1, 1, 1])
    score(folder, [1, 1, 1], failed=[f"hat-{key['with']['hat']}"])
    text = trial.verdict(folder)
    assert "NOT KEPT" in text and "| hat | 6.0 | 0.0 | 0 of 3 |" in text
    score(folder, [1, 1, 1], failed=["hat-1", "hat-2"])
    with pytest.raises(trial.TrialRefused, match="both builds"):
        trial.verdict(folder)
    score(folder, [1, 1, 1], failed=["hut-1"])
    with pytest.raises(trial.TrialRefused, match="unknown build"):
        trial.verdict(folder)


def test_half_a_round_or_a_bad_score_is_refused(folder):
    with pytest.raises(trial.TrialRefused, match="no scores.json"):
        trial.verdict(folder)
    for n in (1, 2, 4, 5):
        score(folder, [1] * n)
        with pytest.raises(trial.TrialRefused, match="not a part of a round"):
            trial.verdict(folder)
    for bad in (11, -1, "7", None, True):
        score(folder, [1, 1, 1])
        d = json.loads((folder / "scores.json").read_text())
        d["scores"]["jug"]["judge2"]["A"] = bad
        (folder / "scores.json").write_text(json.dumps(d))
        with pytest.raises(trial.TrialRefused, match="jug, judge2"):
            trial.verdict(folder)


def test_a_trial_takes_one_lesson_six_objects_and_a_new_folder(tmp_path, folder):
    one = tmp_path / "one.md"
    one.write_text(lessons.text(CARD), encoding="utf-8")
    two = tmp_path / "two.md"
    two.write_text(lessons.text(CARD) * 2, encoding="utf-8")
    trial.new(tmp_path / "ok", one, OBJ)
    for args, why in (((tmp_path / "a", two, OBJ), "one at a time"), ((tmp_path / "a", one, OBJ[:3]), "6 different"),
                      ((tmp_path / "a", one, OBJ[:5] + ["../x"]), "object names"), ((folder, one, OBJ), "not empty"),
                      ((tmp_path / "a", tmp_path / "no.md", OBJ), "no such lesson"), ((tmp_path / "a", None, OBJ), "no such lesson")):
        with pytest.raises(trial.TrialRefused, match=why):
            trial.new(*args)
    assert not (tmp_path / "a").exists()


def test_the_command_works_and_refuses_in_plain_words(tmp_path, capsys):
    one = tmp_path / "one.md"
    one.write_text(lessons.text(CARD), encoding="utf-8")
    go = lambda *w: cli.cmd_trial(cli.parser().parse_args(["trial", *w]))          # noqa: E731
    assert go("new", str(tmp_path / "t"), "--lesson", str(one), "--objects", ",".join(OBJ)) == 0
    assert "Round 1: hat, jug, bell" in capsys.readouterr().out
    with pytest.raises(cli.Refused, match="no scores.json"):
        go("verdict", str(tmp_path / "t"))
    with pytest.raises(cli.Refused, match="6 different"):
        go("new", str(tmp_path / "u"), "--lesson", str(one))


def test_the_public_record_states_the_same_rule():
    record = paths.ROOT.parent / "docs" / "LESSON-TESTS.md"
    if not record.exists():
        pytest.skip("only the plugin is installed")
    text = " ".join(record.read_text(encoding="utf-8").split())
    assert f"rises by {trial.GAIN} or more" in text and "at least five" in text and "wins two of three" in text
    assert trial.WINS == {3: 2, 6: 5} and trial.WORST == 1 and "loses by more than 1." in text
