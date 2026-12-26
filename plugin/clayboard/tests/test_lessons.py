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
    assert "Nothing was sent" in out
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


def _query(link):
    from urllib.parse import parse_qs, urlsplit
    return {k: v[0] for k, v in parse_qs(urlsplit(link).query).items()}


def test_the_form_link_carries_the_lesson_and_names_a_real_field():
    words = lessons.text({**GOOD, "rule": "Keep 25 mm & more: 100 % of it #1 + é"})
    link, filled = lessons.form_link(words, PAIRS)
    q = _query(link)
    assert filled and link.startswith("https://github.com/clayboard/") and q["lesson"] == words.strip()
    assert q["title"] == "Lesson: " + GOOD["title"] and q["template"] == "lesson.yml"
    form = paths.ROOT.parent / ".github" / "ISSUE_TEMPLATE" / "lesson.yml"
    if form.exists():                                       # not there when only the plugin is installed
        assert "id: lesson\n" in form.read_text(encoding="utf-8")


def test_a_very_long_lesson_gets_the_empty_form():
    long = lessons.text({**GOOD, **{k: "é" * 600 for k in ("happened", "cause", "rule", "check")}})
    assert lessons.form_link(long, PAIRS) == (lessons.FORM, False)


def test_a_filled_in_link_survives_the_sign_in_page():
    """That page encodes the address again. A link of 4496 characters passed the first try and failed there."""
    from urllib.parse import quote
    seen = set()
    for n in range(20, 600, 10):
        card = {**GOOD, **{k: ("a, b & c (1/2) " * 40)[:n].strip() for k in ("happened", "cause", "rule", "check")}}
        link, filled = lessons.form_link(lessons.text(card), PAIRS)
        seen.add(filled)
        assert len(quote(link, safe="")) < 5918
    assert seen == {True, False}


def test_a_saved_lesson_edited_by_hand_is_checked_again_before_sharing(tmp_path):
    with pytest.raises(lessons.LessonRefused, match="email"):
        lessons.form_link(lessons.text(GOOD) + "\nask a.b@example.com", PAIRS)
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    for name in ("../secret.txt", str(tmp_path / "secret.txt"), "nope"):
        with pytest.raises(lessons.LessonRefused, match="no saved lesson"):
            lessons.find(name, tmp_path / "kept")


def test_only_share_opens_the_form(tmp_path, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(paths, "LESSONS_DIR", tmp_path / "kept")
    monkeypatch.setattr(cli, "open_link", lambda link: opened.append(link) or True)
    f = tmp_path / "a.json"
    f.write_text(json.dumps(GOOD), encoding="utf-8")

    def run(*words):
        assert cli.cmd_lesson(cli.parser().parse_args(["lesson", *words])) == 0
        return capsys.readouterr().out

    run("add", str(f))
    run("list")
    assert opened == []
    assert "submit button" in run("add", str(f), "--share") and len(opened) == 1
    run("share", "two-close-guide-lines-make-a-ridge")
    assert opened[1] == opened[0] and _query(opened[0])["lesson"].startswith("### Two close")
    with pytest.raises(cli.Refused, match="no saved lesson"):
        cli.cmd_lesson(cli.parser().parse_args(["lesson", "share", "nope"]))
