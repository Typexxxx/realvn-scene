"""Check launcher status parsing with a fake Tailscale command and no services."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

POWERSHELL = shutil.which("powershell.exe") or shutil.which("pwsh")
LAUNCHER = Path(__file__).resolve().parents[1] / "start_janitor.ps1"


@unittest.skipUnless(POWERSHELL, "PowerShell is required for launcher fixtures")
class TailscaleServeStatus(unittest.TestCase):
    def parse(self, status):
        status_section = LAUNCHER.read_text(encoding="utf-8").split("$statusJson =", 1)[1]
        data = json.dumps(status, indent=2)
        script = """
$ErrorActionPreference = 'Stop'
$tailscale = 'Read-FixtureStatus'
function Read-FixtureStatus {
    if (($args -join ' ') -ne 'serve status --json') { throw 'Unexpected CLI command' }
    $global:LASTEXITCODE = 0
    @'
""" + data + """
'@ -split '\r?\n'
}
$statusJson =""" + status_section
        return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
                              encoding="utf-8", capture_output=True, timeout=15)

    def test_private_serve_selects_the_matching_https_tailnet_site(self):
        handler = {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8790"}}}
        unrelated = {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8000"}}}
        result = self.parse({"TCP": {"443": {"HTTPS": True}, "8443": {"HTTPS": True}}, "Web": {
            "wrong.example:443": handler,
            "example.tailnet.ts.net:8443": handler,
            "unrelated.tailnet.ts.net:443": unrelated,
            "example.tailnet.ts.net:443": handler,
        }})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(),
                         "Paste this into Janitor once: https://example.tailnet.ts.net/v1/chat/completions")

    def connect(self, *states):
        """Run the launcher's connection check against a fake CLI that answers these states, the last one for good."""
        text = LAUNCHER.read_text(encoding="utf-8")
        section = text[text.index("function Get-TailscaleState"):text.index("& $tailscale serve --bg")]
        script = """
$ErrorActionPreference = 'Stop'
$tailscale = 'Read-FixtureStatus'
$states = [Collections.Queue]@(""" + ",".join(f"'{s}'" for s in states) + """)
function Read-FixtureStatus {
    if (($args -join ' ') -ne 'status --json') { throw 'Unexpected CLI command' }
    $state = if ($states.Count -gt 1) { $states.Dequeue() } else { $states.Peek() }
    @('{', ('"BackendState": "' + $state + '"'), '}')
}
function Start-Process { Write-Host "opened $(Split-Path $args[0] -Leaf)" }
function Start-Sleep { }
""" + section + "\nWrite-Host 'connected'"
        return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
                              encoding="utf-8", capture_output=True, timeout=60)

    def test_a_connected_tailscale_is_left_alone(self):
        result = self.connect("Running")
        self.assertEqual((result.returncode, result.stdout.split(), result.stderr), (0, ["connected"], ""))

    def test_a_closed_tailscale_is_opened_and_waited_for(self):
        result = self.connect("NoState", "NoState", "Starting", "Running")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout.split("\n")[1:3], ["opened tailscale-ipn.exe", "connected"])

    def test_a_tailscale_that_stays_off_says_what_to_do(self):
        result = self.connect("NoState", "NeedsLogin")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Janitor cannot reach this PC", result.stdout)
        self.assertNotIn("connected\n", result.stdout.replace("not connected", ""))

    def test_missing_web_status_explains_the_private_serve_failure(self):
        result = self.parse({"TCP": {}})
        self.assertEqual(result.returncode, 1)
        self.assertIn("Tailscale Serve did not report an HTTPS .ts.net address", result.stdout)
        self.assertEqual(result.stderr, "")


@unittest.skipUnless(POWERSHELL, "PowerShell is required for launcher fixtures")
class PythonChoice(unittest.TestCase):
    def find(self, env):
        script = ("$ErrorActionPreference = 'Stop'; . '" + str(LAUNCHER.with_name("find_python.ps1")) + "'; "
                  "try { Find-BridgePython } catch { Write-Host $_.Exception.Message; exit 1 }")
        base = {k: v for k, v in os.environ.items() if k.upper() not in ("PATH", "REALVN_PYTHON")}
        return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
                              env={**base, **env}, encoding="utf-8", capture_output=True, timeout=60)

    def test_realvn_python_wins_and_problems_are_explained(self):
        chosen = self.find({"REALVN_PYTHON": sys.executable, "PATH": ""})
        self.assertEqual((chosen.returncode, chosen.stdout.strip()), (0, sys.executable), chosen.stderr)
        missing = self.find({"PATH": ""})
        self.assertEqual(missing.returncode, 1, missing.stderr)
        self.assertIn("Python was not found", missing.stdout)
        with tempfile.TemporaryDirectory() as temp:
            bare = Path(temp, "python.cmd")
            bare.write_text("@exit /b 1\r\n", encoding="ascii")
            without = self.find({"PATH": temp})
        self.assertEqual(without.returncode, 1, without.stderr)
        self.assertIn("-m pip install -r requirements.txt", without.stdout)
