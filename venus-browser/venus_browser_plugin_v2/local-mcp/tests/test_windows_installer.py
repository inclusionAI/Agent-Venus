"""Exercise install.ps1 under pwsh with isolated stand-ins for Windows executables."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PWSH = shutil.which("pwsh")


@unittest.skipUnless(PWSH and sys.platform.startswith("linux"), "requires pwsh and POSIX executable fixtures")
class PowerShellInstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="venus ps ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.script = self.root / "install.ps1"
        # No test can download or run a real installer. Return a corrupt ARM64
        # wheel when requested so the checksum guard runs before extraction.
        self.script.write_text(r"""
function Invoke-WebRequest {
    param([switch]$UseBasicParsing, $Uri, $TimeoutSec, $OutFile)
    if (!$env:BAD_WHEEL) { throw 'Unexpected network request' }
    Add-Content -LiteralPath (Join-Path $env:FIXTURE_ROOT 'urls') -Value $Uri
    if ($OutFile) { Set-Content -LiteralPath $OutFile -Value 'broken'; return }
    if ($Uri.Host -ne 'pypi.org') { throw 'HTTP 403' }
    return @{Content = '<a href="uv-1.0.0-py3-none-win_arm64.whl#sha256=' + ('0' * 64) + '">uv</a>'}
}
""" + (ROOT / 'install.ps1').read_text())
        self.install = self.root / "MCP with spaces"
        self.stub = self.root / "stub"
        self.stub.write_text(f"#!{sys.executable}\n" + r"""
import json, os, sys, shutil
from pathlib import Path
root = Path(os.environ['FIXTURE_ROOT'])
args = sys.argv[1:]
name = Path(sys.argv[0]).name
with (root/'events').open('a') as log:
    print(json.dumps([name, args, os.getenv('PIP_INDEX_URL'), os.getenv('UV_PYTHON_INSTALL_MIRROR')]), file=log)
if name == 'uv.exe':
    if args[:2] == ['python','find']: sys.exit(1)
    if args[:2] == ['python','install'] and os.getenv('UV_PYTHON_INSTALL_MIRROR'): sys.exit(1)
if args[:2] == ['-I','-c'] and Path(sys.argv[0]).parent == root and os.getenv('OLD_PYTHON'):
    sys.exit(1)
if 'find_spec' in str(args) and os.getenv('NO_PIP') and not (root/'seeded').exists():
    sys.exit(1)
if args[:3] == ['-I','-m','ensurepip']: (root/'seeded').touch()
if 'venv' in args:
    folder = Path(args[-1])/'Scripts'
    folder.mkdir(parents=True,exist_ok=True)
    for exe in ('python.exe','pythonw.exe'):
        shutil.copy2(root/'stub',folder/exe)
if 'pip' in args and 'install' in args and '--dry-run' not in args:
    if os.getenv('FAIL_INDEX') and os.getenv('PIP_INDEX_URL')!='https://pypi.org/simple': sys.exit(1)
    (Path(os.environ['VENUS_INSTALL_DIR'])/'venv/Scripts/venus-mcp-service.exe').touch()
""")
        self.stub.chmod(0o755)

    def run_script(self, **extra):
        env = {k:v for k,v in os.environ.items() if not k.startswith(('UV_', 'VENUS_', 'PIP_'))}
        env.update(HOME=str(self.root), PATH=str(self.root) + os.pathsep + '/usr/bin:/bin',
                   PROCESSOR_ARCHITECTURE='AMD64', FIXTURE_ROOT=str(self.root),
                   VENUS_INSTALL_DIR=str(self.install), POWERSHELL_TELEMETRY_OPTOUT='1')
        env.update(extra)
        log = self.root / 'events'
        log.write_text('')
        result = subprocess.run([PWSH, '-NoProfile', '-NonInteractive', '-File', str(self.script), '--port', '38765'],
                                cwd=self.root, env=env, capture_output=True, text=True, timeout=25)
        return result, [json.loads(line) for line in log.read_text().splitlines()]

    def test_native_install_and_unseeded_upgrade(self):
        shutil.copy2(self.stub, self.root / 'python.exe')
        result, calls = self.run_script(FAIL_INDEX='1', PIP_TARGET='/ignored')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(c[0]=='uv.exe' for c in calls))
        self.assertEqual([c[2] for c in calls if 'pip' in c[1] and 'install' in c[1]],
                         ['https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple','https://pypi.org/simple'])
        self.assertEqual(calls[-1][1][-2:], ['--port', '38765'])
        self.assertTrue((self.install/'service.cmd').exists())
        result, calls = self.run_script(NO_PIP='1', UV_INDEX_URL='https://example.test/simple')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.root/'seeded').exists())
        self.assertFalse(any('venv' in c[1] for c in calls))
        self.assertEqual([c[1][2] for c in calls if 'venus_mcp.background' in c[1]], ['stop','install'])
        self.assertEqual([c[2] for c in calls if 'pip' in c[1] and 'install' in c[1]], ['https://example.test/simple'])

    def test_launcher_and_explicit_index(self):
        shutil.copy2(self.stub, self.root / 'py.exe')
        result, calls = self.run_script(FAIL_INDEX='1', PIP_INDEX_URL='https://private.test/simple')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls[0][1][0], '-3')
        self.assertEqual([c[2] for c in calls if 'pip' in c[1] and 'install' in c[1]], ['https://private.test/simple'])

    def test_old_python_uses_uv_and_retries_default_python_mirror(self):
        for name in ['python.exe','uv.exe']:
            shutil.copy2(self.stub, self.root/name)
        result, calls = self.run_script(OLD_PYTHON='1')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        mirrors = [c[3] for c in calls if c[1][:2]==['python','install']]
        self.assertIn('mirrors.ustc.edu.cn',mirrors[0])
        self.assertEqual(mirrors[1:], [None])
        self.assertTrue(any(c[1][:2]==['pip','install'] for c in calls))

    def test_uv_mirror_fallback_checks_arm64_wheel_before_execution(self):
        result, calls = self.run_script(BAD_WHEEL='1', PROCESSOR_ARCHITEW6432='ARM64')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('checksum mismatch', result.stderr)
        urls = (self.root/'urls').read_text().splitlines()
        self.assertIn('mirrors.tuna.tsinghua.edu.cn',urls[0])
        self.assertEqual(urls[1], 'https://pypi.org/simple/uv/')
        self.assertIn('win_arm64.whl',urls[2])
        self.assertFalse((self.install/'bin/uv.exe').exists())
        self.assertEqual(calls, [])

    def test_offline_bundle_verifies_payload_before_running_anything(self):
        offline = self.root/'offline'
        (offline/'python').mkdir(parents=True)
        files = ['python/python.exe','python/pythonw.exe','uv.exe']
        for name in files:
            shutil.copy2(self.stub, offline/name)
        manifest = dict(format=1,platform='windows-x64',
                        files={name:hashlib.sha256((offline/name).read_bytes()).hexdigest() for name in files})
        (offline/'manifest.json').write_text(json.dumps(manifest))
        result, calls = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        installs = [c[1] for c in calls if c[1][:2]==['pip','install']]
        self.assertEqual(len(installs),2)
        self.assertTrue(all('--offline' in args and '--require-hashes' in args for args in installs))
        (offline/'uv.exe').write_text('damaged')
        result, calls = self.run_script()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('checksum mismatch',result.stderr)
        self.assertEqual(calls,[])


if __name__ == '__main__':
    unittest.main()
