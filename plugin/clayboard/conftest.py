import os, pathlib, sys, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).parent))
# Tests never touch the real ~/.clayboard: paths.py reads this once, at import.
os.environ["CLAYBOARD_HOME"] = tempfile.mkdtemp(prefix="clayboard-test-home-")
# A per-use key in the shell that runs the tests must not turn them red (jobs refuse while one is set); a test that
# wants one sets it itself.
import settings  # noqa: E402
for _k in settings.PAID_ENV:
    os.environ.pop(_k, None)
# No test starts a real CLI: every job's pre-check asks the installed tool whether it knows the bench's options
# (cliprobe.py). Here it always "knows" them; a test that wants a refusal passes its own runner or sets RUN.
import types  # noqa: E402
import cliprobe  # noqa: E402
cliprobe.RUN = lambda cmd, **kw: types.SimpleNamespace(returncode=0, stdout="", stderr="")
