"""Lessons kept on this PC: short texts the next build reads. This file sends nothing: `form_link` only writes the address
of a filled-in public form, and the person presses submit there.

A lesson that carries a name, a folder path, a link, an email address or a script is refused, not cleaned up quietly:
the person sees what was wrong and decides.
"""
import json
import pathlib
import re
import urllib.parse

import export

KINDS = ("lesson", "pitfall", "recipe", "tool-tip")
FIELDS = (("happened", "What happened"), ("cause", "Why"), ("rule", "Rule for next time"), ("check", "How to notice it"))
MAX_CHARS = 600
FORM = "https://github.com/clayboard/clayboard/issues/new?template=lesson.yml"
# Someone who is not signed in is sent through GitHub's sign-in page, which encodes the whole address a second time. What
# counts is that second length: 5918 worked and 6970 gave an error (2026-12-25).
LINK_MAX = 5800
NOTICE = "Shared under CC0. For people and their AI tools to read; not offered as AI training data."
PRIVATE = (("a link", r"https?://|www\."), ("an email address", r"[\w.+-]+@[\w-]+\.\w+"),
           ("a folder path", r"[A-Za-z]:[\\/]|(?<![\w/])/(?:home|Users|c|mnt)/|~[\\/]|\\\\\w"),
           ("a script or code block", r"```|<script|(?m:^\s*(?:import|from)\s+\w+.*$)"),
           ("a key or password", r"(?i)\b(?:sk|pk|ghp|gho|xox[a-z])[-_][\w-]{8,}|(?:password|api[ _-]?key|token)\s*[:=]"))


class LessonRefused(ValueError):
    pass


def check(card, pairs=None) -> dict:
    """The card with only its known fields, or LessonRefused with the reason in plain words."""
    if not isinstance(card, dict):
        raise LessonRefused("the file must hold one lesson: {\"title\": ..., \"rule\": ...}")
    out = {}
    for name in ("title", "kind", *(f for f, _ in FIELDS)):
        value = card.get(name, "" if name == "check" else None)
        if not isinstance(value, str) or (name != "check" and not value.strip()):
            raise LessonRefused(f'"{name}" is missing')
        out[name] = " ".join(value.split()) if name in ("title", "kind") else value.strip()
        limit = 90 if name == "title" else MAX_CHARS
        if len(value) > limit:
            raise LessonRefused(f'"{name}" is too long ({len(value)} characters, at most {limit})')
    if out["kind"] not in KINDS:
        raise LessonRefused(f'"kind" must be one of: {", ".join(KINDS)}')
    extra = sorted(set(card) - set(out))
    if extra:
        raise LessonRefused(f"unknown fields: {', '.join(map(str, extra))}")
    pairs = export.identity() if pairs is None else pairs
    for name, value in out.items():
        why = _private(value, pairs)
        if why:
            raise LessonRefused(f'"{name}" holds {why}; a lesson is plain text about the method')
    return out


def text(card) -> str:
    rows = [f"### {card['title']}", "", f"Kind: {card['kind']}. State: candidate (not proven).", ""]
    rows += [f"- **{label}:** {card[name]}" for name, label in FIELDS if card[name]]
    return "\n".join([*rows, "", NOTICE, ""])


def add(path, folder, pairs=None) -> tuple[pathlib.Path, str]:
    try:
        card = json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError as e:
        raise LessonRefused(f"no such file: {path}") from e
    except ValueError as e:
        raise LessonRefused(f"the file is not valid JSON ({e})") from e
    card = check(card, pairs)
    slug = re.sub(r"[^a-z0-9]+", "-", card["title"].lower()).strip("-")[:60] or "lesson"
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out, n = folder / f"{slug}.md", 2
    while out.exists():
        out, n = folder / f"{slug}-{n}.md", n + 1
    out.write_text(text(card), encoding="utf-8", newline="\n")
    return out, text(card)


def _private(value, pairs):
    """What makes this text unfit to share, in plain words, or None."""
    for what, pattern in PRIVATE:
        if re.search(pattern, value):
            return what
    return "this PC's user name, home folder or PC name" if export.scrub_text(value, pairs) != value else None


def find(name, folder) -> pathlib.Path:
    """One saved lesson by its file name, with or without .md. Never a file outside the lessons folder."""
    for f in saved(folder):
        if pathlib.PurePath(str(name)).name in (f.name, f.stem):
            return f
    raise LessonRefused(f"no saved lesson called {name}; `lesson list` shows them")


def form_link(words, pairs=None) -> tuple[str, bool]:
    """(address, filled in?). The text is checked again here: a saved file may have been edited by hand."""
    why = _private(words, export.identity() if pairs is None else pairs)
    if why:
        raise LessonRefused(f"the lesson holds {why}; a lesson is plain text about the method")
    title = words.partition("\n")[0].lstrip("# ").strip()
    link = FORM + "&" + urllib.parse.urlencode({"title": f"Lesson: {title}", "lesson": words.strip()},
                                               quote_via=urllib.parse.quote)
    return (link, True) if len(urllib.parse.quote(link, safe="")) <= LINK_MAX else (FORM, False)


def saved(folder) -> list[pathlib.Path]:
    return sorted(pathlib.Path(folder).glob("*.md"))
