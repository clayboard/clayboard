"""Lessons: a good one is saved and printed; anything private or not plain text is refused with a reason."""
import json

import cli
import lessons
import paths
import pytest

GOOD = {"title": "Two close guide lines make a ridge", "kind": "lesson", "happened": "A bright ridge ran along the lid.",
        "cause": "Two guide lines lay 2 mm apart.", "rule": "Keep 25 mm between guide lines.", "check": "Stripe picture."}
PAIRS = [(r"(?<![A-Za-z0-9])somebody(?![A-Za-z0-9])", "<user>")]


def test_a_good_lesson_is_kept_and_marked_as_not_proven(tmp_path):
    f = tmp_path / "a.json"
    f.write_text(json.dumps(GOOD), encoding="utf-8")
    one, words = lessons.add(f, tmp_path / "kept", PAIRS)
    two, _ = lessons.add(f, tmp_path / "kept", PAIRS)
    assert one != two and lessons.saved(tmp_path / "kept") == sorted([one, two])
    assert "not proven" in words and "CC0" in words and "not offered as AI training data" in words
    assert GOOD["rule"] in one.read_text(encoding="utf-8")


@pytest.mark.parametrize("bad, why", [
    ("see https://example.com/part", "link"), ("ask me at a.b@example.com", "email"),
    (r"it was in C:\Users\x\job", "folder path"), ("/home/x/job had it", "folder path"),
    ("run ```rm -rf```", "script"), ("import os", "script"), ("password: hunter2", "key or password"),
    ("somebody built this", "user name"), ("x" * 601, "too long"), ("", "missing"), (7, "missing")])
def test_private_or_unusable_text_is_refused(bad, why):
    with pytest.raises(lessons.LessonRefused, match=why):
        lessons.check({**GOOD, "rule": bad}, PAIRS)


def test_ordinary_words_are_not_refused():
    lessons.check({**GOOD, "rule": "Read x/y from the grid, 2/3 of the way; import the line from photo two."}, PAIRS)


def test_unknown_kind_and_extra_fields_are_refused():
    with pytest.raises(lessons.LessonRefused, match="kind"):
        lessons.check({**GOOD, "kind": "photo"}, PAIRS)
    with pytest.raises(lessons.LessonRefused, match="unknown fields"):
        lessons.check({**GOOD, "photo": "x"}, PAIRS)


def test_the_command_says_that_nothing_was_sent(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(paths, "LESSONS_DIR", tmp_path / "kept")
    f = tmp_path / "a.json"
    f.write_text(json.dumps(GOOD), encoding="utf-8")
    assert cli.cmd_lesson(cli.parser().parse_args(["lesson", "add", str(f)])) == 0
    out = capsys.readouterr().out
    assert "Nothing was sent" in out and lessons.FORM in out
    f.write_text("not json", encoding="utf-8")
    with pytest.raises(cli.Refused, match="not valid JSON"):
        cli.cmd_lesson(cli.parser().parse_args(["lesson", "add", str(f)]))


def test_make_stays_inside_the_chat():
    """/clayboard:make must never start a second Claude: it is an ordinary chat that uses local tools."""
    body = (paths.ROOT / "commands" / "make.md").read_text(encoding="utf-8")
    assert "claude -p" not in body and "--detach" not in body and "starts no other Claude" in body
    for tool in paths.PHOTO_KIT.glob("*.py"):
        assert "claude" not in tool.read_text(encoding="utf-8").lower(), tool.name


def test_the_kit_lists_its_tools(capsys):
    assert cli.cmd_kit(cli.parser().parse_args(["kit"])) == 0
    out = capsys.readouterr().out
    method = (paths.ROOT / "playbook" / "METHOD.md").read_text(encoding="utf-8")
    import re
    for name in set(re.findall(r"`KIT (\w+)", method)) - {"where"}:
        assert f"\n{name}" in "\n" + out, name
    with pytest.raises(cli.Refused, match="no tool"):
        cli.cmd_kit(cli.parser().parse_args(["kit", "nope"]))
