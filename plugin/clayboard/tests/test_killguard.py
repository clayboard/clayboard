import io
import json

import pytest

import killguard
from killguard import blocked

BLOCK = [
    "taskkill /F /IM python.exe",
    "taskkill //F //IM python.exe; taskkill //F //IM py.exe",          # the 2026-11-12 incident, git-bash form
    "TASKKILL /im blender.exe /f",
    "taskkill /F /FI \"IMAGENAME eq blender.exe\"",
    "taskkill /F",                                                      # no /PID at all
    "taskkill /PID 123 /IM python.exe",                                 # /IM wins over /PID
    "cmd /c taskkill /f /im blender.exe",
    "py -c \"import os; os.system('taskkill /F /IM blender.exe')\"",
    "echo start\nsleep 5\ntaskkill //F //IM blender.exe\necho done",    # multi-line
    "Stop-Process -Name blender -Force",
    "stop-process -n blender",
    "Stop-Process -ProcessName python",
    "spps -Name blender",
    "Get-Process blender | Stop-Process",
    "gps python* | spps -Force",
    "ps | ? Name -eq blender | kill",
    "Get-Process -Name blender | ForEach-Object { $_.Kill() }",
    "(Get-Process blender).Kill()",
    "$p = Get-Process blender; Stop-Process -Id $p.Id",
    "Stop-Process -InputObject $x",
    "[System.Diagnostics.Process]::GetProcessesByName('blender') | % { $_.Kill() }",
    "kill $(pgrep blender)",
    "kill `pidof blender`",
    "kill -9 -1",
    "kill 0",
    "pkill blender",
    "pkill -f blender",
    "killall blender",
    "tskill blender",
    "wmic process where name='blender.exe' delete",
    "wmic process where \"name like '%python%'\" call terminate",
    "Get-CimInstance Win32_Process -Filter \"Name='blender.exe'\" | Invoke-CimMethod -MethodName Terminate",
    "Get-WmiObject Win32_Process | Remove-CimInstance",
    "shutdown /r /t 0",
    "shutdown.exe -s",
    "Restart-Computer -Force",
    "Stop-Computer",
    "powershell -NoProfile -Command \"Stop-Process -Name blender\"",
    "py -c \"import psutil\nfor p in psutil.process_iter(): p.kill()\"",
]

ALLOW = [
    "taskkill /PID 4242 /F",
    "taskkill //PID 4242 //T //F",
    "Stop-Process -Id 4242 -Force",
    "Stop-Process -Id $proc.Id",
    "$p = Start-Process blender -PassThru; Stop-Process -Id $p.Id",
    "spps -Id 4242",
    "kill 4242",
    "kill -9 4242",
    "kill $!",
    "kill %1",
    "\"C:/Program Files/Blender Foundation/Blender 5.0/blender.exe\" -b --factory-startup -P build.py",
    "py look.py out/part.glb q-fl out/q-fl.png --sizes 100,50,80",
    "ls ./out/images",                                                   # '/im' inside a path, no taskkill
    "py -c \"import subprocess; p = subprocess.Popen(['x']); p.kill()\"",  # a Popen the builder started
    "echo 'skill check' && cat skill.md",
    "Get-ChildItem out -Filter *.png",
    "py camera_fit.py --iterations 200",
]


@pytest.mark.parametrize("cmd", BLOCK)
def test_blocks_kill_by_name_or_broad(cmd):
    assert blocked(cmd), cmd


@pytest.mark.parametrize("cmd", ALLOW)
def test_allows_own_pid_and_ordinary_work(cmd):
    assert blocked(cmd) is None, cmd


def run_main(payload):
    out, err = io.StringIO(), io.StringIO()
    code = killguard.main(io.StringIO(payload), out, err)
    return code, out.getvalue(), err.getvalue()


def test_main_denies_with_reason():
    code, out, err = run_main(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                          "tool_input": {"command": "taskkill //F //IM python.exe"}}))
    assert code == 2 and "by PID" in err


def test_main_powershell_tool():
    code, _, err = run_main(json.dumps({"tool_name": "PowerShell", "tool_input": {"command": "spps -Name x"}}))
    assert code == 2 and "by PID" in err


def test_main_allows():
    code, out, err = run_main(json.dumps({"tool_name": "Bash", "tool_input": {"command": "kill 4242"}}))
    assert code == 0 and err == ""


def test_main_fails_closed_on_garbage():
    code, _, err = run_main("not json")
    assert code == 2 and err


def test_settings_wire_hook_and_deny():
    s = killguard.settings()
    pre = s["hooks"]["PreToolUse"]
    assert {"Bash", "PowerShell"} <= set(pre[0]["matcher"].split("|"))
    assert "killguard.py" in pre[0]["hooks"][0]["command"]
    deny = s["permissions"]["deny"]
    assert any(d.startswith("Bash(") and "taskkill" in d.lower() for d in deny)
    assert any(d.startswith("PowerShell(") and "stop-process" in d.lower() for d in deny)
    assert not any("PID" in d for d in deny)                     # a PID kill stays allowed


def test_settings_read_only_dirs_both_path_forms(tmp_path):
    deny = killguard.settings(read_only_dirs=[tmp_path])["permissions"]["deny"]
    posix = tmp_path.as_posix()                                  # C:/Users/...
    rooted = "//" + posix.replace(":", "", 1)                    # //C/Users/... (both forms proven live)
    for tool in ("Edit", "Write"):
        assert f"{tool}({posix}/**)" in deny and f"{tool}({rooted}/**)" in deny
