"""A grader dict for tests: the shipped two-vendor panel with the current rubric and defect-list fingerprints."""
import grade
import paths


def grader(**over) -> dict:
    g = {"version": 1, "label": "reference",
         "panel": [{"id": "claude-grader", "harness": "claude-cli", "model": "claude-opus-5-5", "calls": 2},
                   {"id": "gpt-grader", "harness": "codex-cli", "model": "gpt-6-astra", "effort": "high", "calls": 2}],
         "swap": {"claude-opus-5-5": "claude-fable-5-2"}, "max_turns": 15, "call_max_minutes": 15,
         "rubric_sha": grade.text_sha(paths.TOOL_DIR / "prompts" / "grade.md"),
         "defects_sha": grade.text_sha(paths.DEFAULTS / "defect-types.json"),
         "unstable_spread": 3.4, "drift_delta": 1.1, "anchors": []}
    g.update(over)
    return g
