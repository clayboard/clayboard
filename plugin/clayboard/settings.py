"""Where things live on this PC, and the run caps. Order for every value: environment variable, then
<home>/settings.json, then the shipped default. Nothing here is fixed to one person's machine."""
import glob
import json
import os
import pathlib
import re
import shutil

TOOL_DIR = pathlib.Path(__file__).resolve().parent
DEFAULT_BUDGET = TOOL_DIR / "defaults" / "budget.json"
BUDGET_KEYS = ("runs_per_week", "part_max_turns", "part_max_minutes")
BLENDER_PATTERNS = (r"C:/Program Files/Blender Foundation/Blender */blender.exe",
                    "/Applications/Blender.app/Contents/MacOS/Blender", "/usr/bin/blender", "/snap/bin/blender")


def home() -> pathlib.Path:
    """The user's data folder (runs, jobs, scoreboard, fetched packs): ~/.clayboard unless CLAYBOARD_HOME is set.
    Under the user's profile, not AppData: the Claude desktop app shows its shells a redirected AppData, so a run
    started there would be invisible from a normal terminal."""
    env = os.environ.get("CLAYBOARD_HOME")
    return pathlib.Path(env).expanduser().resolve() if env else (pathlib.Path.home() / ".clayboard").resolve()


class SettingsBroken(ValueError):
    """settings.json cannot be used; the message names the file and the fix."""

    def __init__(self, f, why: str):
        super().__init__(f"{f} is damaged ({why}): correct it, or delete it to use the defaults")


def _file(home_dir=None) -> pathlib.Path:
    return pathlib.Path(home_dir or home()) / "settings.json"


def load(home_dir=None) -> dict:
    f = _file(home_dir)
    if not f.exists():
        return {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:                             # not JSON, or not UTF-8 text
        raise SettingsBroken(f, f"not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise SettingsBroken(f, "it must be a JSON object, { ... }")
    return data


def save(values: dict, home_dir=None) -> pathlib.Path:
    d = pathlib.Path(home_dir or home())
    d.mkdir(parents=True, exist_ok=True)
    f = d / "settings.json"
    # Whole or not at all: a job that is running reads this file before every builder and judge call.
    tmp = d / "settings.json.tmp"
    tmp.write_text(json.dumps({**load(d), **values}, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, f)
    return f


def _version_key(path) -> tuple:
    """Newest Blender first: 'Blender 10.1' sorts above 'Blender 5.0' (plain text order would not)."""
    return tuple(int(n) for n in re.findall(r"\d+", pathlib.Path(path).parent.name))


def _blender_candidates(patterns=BLENDER_PATTERNS, which=shutil.which) -> list[pathlib.Path]:
    found = []
    on_path = which("blender")
    if on_path:
        found.append(pathlib.Path(on_path))
    for pattern in patterns:
        found += [pathlib.Path(p) for p in sorted(glob.glob(pattern), key=_version_key, reverse=True)]
    return found


def find_blender(home_dir=None, candidates=None):
    """Path to the Blender program, or None. CLAYBOARD_BLENDER, then settings.json "blender" (either is returned as
    given, so doctor can say 'not found at <that path>'), then PATH, then the usual install folders, newest first."""
    for value in (os.environ.get("CLAYBOARD_BLENDER"), _blender_setting(home_dir)):
        if value:
            return pathlib.Path(value)
    for p in (_blender_candidates() if candidates is None else candidates):
        if pathlib.Path(p).exists():
            return pathlib.Path(p)
    return None


def _blender_setting(home_dir=None):
    value = load(home_dir).get("blender")
    if value is not None and not isinstance(value, str):
        raise SettingsBroken(_file(home_dir), '"blender" must be the path to the blender program, in quotes')
    return value


def budget(home_dir=None) -> dict:
    """The run caps: shipped defaults, each overridable in settings.json. They protect the user's own subscription
    limits, and their spending when they chose to use their own API key (own_key)."""
    b = {k: v for k, v in json.loads(DEFAULT_BUDGET.read_text(encoding="utf-8")).items() if k in BUDGET_KEYS}
    user = load(home_dir)
    for k in BUDGET_KEYS:
        if k in user:
            if not isinstance(user[k], int) or isinstance(user[k], bool) or user[k] < 1:
                raise SettingsBroken(_file(home_dir), f"{k} must be a whole number of at least 1")
            b[k] = user[k]
    return b


def check(home_dir=None) -> None:
    """Raise SettingsBroken when any value in settings.json cannot be used (cli.py checks this before a command)."""
    _blender_setting(home_dir)
    panel = load(home_dir).get("panel")
    if panel is not None and not isinstance(panel, str):
        raise SettingsBroken(_file(home_dir), '"panel" must be a panel name in quotes, for example "one-vendor"')
    budget(home_dir)
    own_key(home_dir)


# With any of these set, the Claude command-line tool bills per use instead of using the signed-in subscription.
# By default the runner refuses to start a job while one is set, so nobody is billed by surprise. That default is
# the person's to switch off (own_key below): the tool's own ways of signing in are theirs to use.
PAID_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")
OWN_KEY = "use_my_api_key"


def paid_env(env=None) -> list[str]:
    env = os.environ if env is None else env
    return [k for k in PAID_ENV if env.get(k)]


def own_key(home_dir=None) -> bool:
    """True when the person chose, in settings.json, to let Claude Code use their own API key (billed per use).
    Asked for by Claude Code's rules for anything that runs it: no sign-in method built into it may be restricted.
    Only true or false counts; anything else is a damaged file, never a silent yes."""
    value = load(home_dir).get(OWN_KEY, False)
    if not isinstance(value, bool):
        raise SettingsBroken(_file(home_dir), f'"{OWN_KEY}" must be true or false, without quotes')
    return value


def own_key_or_off(home_dir=None) -> bool:
    """own_key for every place that must not stop on a damaged settings.json (doctor, and each start of an AI
    tool in the middle of a job): a file that cannot be read is never a yes."""
    try:
        return own_key(home_dir)
    except SettingsBroken:
        return False


def blocking_paid(env=None, home_dir=None) -> list[str]:
    """The per-use variables that stop a job: those set in this shell, or none when the person chose their key."""
    return [] if own_key_or_off(home_dir) else paid_env(env)


def billed_per_use(env=None, home_dir=None) -> bool:
    """True when a job started now would bill: the person chose their own key AND one is set in this shell."""
    return own_key_or_off(home_dir) and bool(paid_env(env))


# Codex's own per-use keys. They do not refuse a job (many people keep OPENAI_API_KEY set for other programs):
# they are simply never handed to an AI tool.
CODEX_KEY_ENV = ("OPENAI_API_KEY", "CODEX_API_KEY")


def subscription_env(env=None, home_dir=None) -> dict:
    """The environment for an AI tool's process: a copy with every per-use key removed, so the tool can only use
    the subscription it is signed in with. Every place that starts claude or codex passes this. When the person
    chose their own key (own_key), Claude Code's own variables are left in; Codex's are removed either way."""
    env = os.environ if env is None else env
    drop = set(CODEX_KEY_ENV if own_key_or_off(home_dir) else PAID_ENV + CODEX_KEY_ENV)
    return {k: v for k, v in env.items() if k.upper() not in drop}
