"""Exercise the shell installer with fake downloads and service registration."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
ENV_KEYS = ['UV_DEFAULT_INDEX', 'UV_INDEX_URL', 'UV_DOWNLOAD_URL', 'UV_PYTHON_INSTALL_MIRROR']


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='venus-installer-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root/'bin'
        self.bin.mkdir()
        self.install = self.root/"installed with spaces and 'quotes'"
        self.log = self.root/'commands.jsonl'
        # Do not accidentally select an actual uv from the developer's PATH.
        for name in ['sh', 'mkdir', 'dirname', 'mktemp', 'rm', 'chmod', 'cat']:
            (self.bin/name).symlink_to(shutil.which(name))
        self.stub = self.root/'stub'
        self.stub.write_text(f'#!{sys.executable}\n'+r'''
import json, os, pathlib, shlex, sys
args = sys.argv[1:]
name = pathlib.Path(sys.argv[0]).name
root = pathlib.Path(os.environ['FIXTURE_ROOT'])
with (root/'commands.jsonl').open('a') as log:
    log.write(json.dumps({'name':name,'args':args,'env':{key:os.environ.get(key) for key in
        ['UV_DEFAULT_INDEX','UV_INDEX_URL','UV_DOWNLOAD_URL','UV_PYTHON_INSTALL_MIRROR']}})+'\n')
if name == 'curl':
    out = pathlib.Path(args[args.index('-o')+1])
    # A trusted local fixture stands in for the downloaded uv installer.
    out.write_text('"'+sys.executable+'" - <<\'BOOT\'\n'
        'import os, pathlib, shutil\n'
        'dst=pathlib.Path(os.environ["UV_INSTALL_DIR"])/"uv"\n'
        'dst.parent.mkdir(parents=True,exist_ok=True)\n'
        'shutil.copy2(pathlib.Path(os.environ["FIXTURE_ROOT"])/"stub",dst)\n'
        'BOOT\n')
elif name == 'uv':
    if args[:2] == ['python','find']:
        sys.exit(0 if os.environ.get('FIXTURE_PYTHON_PRESENT')=='1' or (root/'python-ready').exists() else 1)
    if args[:2] == ['python','install']:
        if os.environ.get('FIXTURE_DOWNLOAD_FAIL') == '1': sys.exit(7)
        (root/'python-ready').touch()
    elif args[0] == 'venv':
        folder=pathlib.Path(args[-1])/'bin';folder.mkdir(parents=True,exist_ok=True)
        for executable in ['python','venus-mcp-service']:
            target=folder/executable
            if not target.exists(): target.symlink_to(root/'stub')
    elif args[0] == '--version': print('uv fixture')
elif name == 'python' and args[:2] != ['-m','venus_mcp.installation']:
    os.execv(sys.executable,[sys.executable,*args])
''')
        self.stub.chmod(0o755)
        (self.bin/'curl').symlink_to(self.stub)

    def run_install(self, *, cached_uv=False, running=False, **overrides):
        if cached_uv:
            target=self.install/'bin/uv';target.parent.mkdir(parents=True)
            shutil.copy2(self.stub,target)
        if running:
            target=self.install/'venv/bin/venus-mcp-service';target.parent.mkdir(parents=True)
            target.symlink_to(self.stub)
        env={key:value for key,value in os.environ.items() if not key.startswith(('UV_', 'VENUS_'))}
        env.update(PATH=str(self.bin), FIXTURE_ROOT=str(self.root), VENUS_INSTALL_DIR=str(self.install))
        env.update(overrides)
        result=subprocess.run(['sh',str(ROOT/'install.sh'),'--port','38765'],env=env,text=True,capture_output=True)
        events=[json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []
        return result,events

    def test_fresh_install_downloads_uv_python_and_packages_with_domestic_sources(self):
        result,events=self.run_install()
        self.assertEqual(result.returncode,0,result.stderr)
        download=next(e for e in events if e['name']=='curl')
        self.assertIn('https://mirrors.ustc.edu.cn/github-release/astral-sh/uv/LatestRelease/uv-installer.sh',download['args'])
        python=next(e for e in events if e['args'][:2]==['python','install'])
        self.assertIn('mirrors.ustc.edu.cn',python['env']['UV_PYTHON_INSTALL_MIRROR'])
        packages=next(e for e in events if e['args'][:2]==['pip','install'])
        self.assertEqual(packages['env']['UV_DEFAULT_INDEX'],'https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple')
        self.assertIn(shlex.quote(str(self.install/'service.sh'))+' restart',result.stdout)
        registration=next(e for e in events if e['name']=='venus-mcp-service')
        self.assertEqual(registration['args'][:3],['install','--port','38765'])

    def test_cached_python_reuses_uv_and_downloads_no_runtime(self):
        result,events=self.run_install(cached_uv=True,running=True,FIXTURE_PYTHON_PRESENT='1')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(any(e['name']=='curl' or e['args'][:2]==['python','install'] for e in events))
        actions=[e['args'][0] for e in events if e['name']=='venus-mcp-service']
        self.assertEqual(actions,['stop','install'])

    def test_missing_python_refreshes_existing_uv_before_downloading(self):
        result,events=self.run_install(cached_uv=True)
        self.assertEqual(result.returncode,0,result.stderr)
        curl=next(i for i,e in enumerate(events) if e['name']=='curl')
        python=next(i for i,e in enumerate(events) if e['args'][:2]==['python','install'])
        self.assertLess(curl,python)

    def test_official_mode_has_no_injected_mirrors(self):
        result,events=self.run_install(VENUS_DOWNLOAD_SOURCE='official')
        self.assertEqual(result.returncode,0,result.stderr)
        download=next(e for e in events if e['name']=='curl')
        self.assertIn('https://astral.sh/uv/0.9.5/install.sh',download['args'])
        for event in events:
            self.assertTrue(all(value is None for value in event['env'].values()))

    def test_custom_mirrors_and_legacy_index_are_preserved(self):
        overrides={'VENUS_UV_INSTALLER_URL':'https://example.test/install.sh',
                   'UV_DOWNLOAD_URL':'https://example.test/uv',
                   'UV_PYTHON_INSTALL_MIRROR':'https://example.test/python',
                   'UV_INDEX_URL':'https://example.test/simple'}
        result,events=self.run_install(**overrides)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn(overrides['VENUS_UV_INSTALLER_URL'],next(e for e in events if e['name']=='curl')['args'])
        for event in events:
            self.assertEqual(event['env']['UV_DEFAULT_INDEX'],None)
            for key in ENV_KEYS[1:]: self.assertEqual(event['env'][key],overrides[key])

    def test_python_download_failure_does_not_stop_existing_service(self):
        result,events=self.run_install(cached_uv=True,running=True,FIXTURE_DOWNLOAD_FAIL='1')
        self.assertNotEqual(result.returncode,0)
        self.assertTrue(any(e['args'][:2]==['python','install'] for e in events))
        self.assertFalse(any(e['name']=='venus-mcp-service' for e in events))

    def test_explicit_default_index_is_not_replaced(self):
        index='https://example.test/private/simple'
        result,events=self.run_install(cached_uv=True,FIXTURE_PYTHON_PRESENT='1',UV_DEFAULT_INDEX=index)
        self.assertEqual(result.returncode,0,result.stderr)
        packages=next(e for e in events if e['args'][:2]==['pip','install'])
        self.assertEqual(packages['env']['UV_DEFAULT_INDEX'],index)

    def test_invalid_source_fails_before_any_download(self):
        result,events=self.run_install(VENUS_DOWNLOAD_SOURCE='typo')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Unknown VENUS_DOWNLOAD_SOURCE',result.stderr)
        self.assertEqual(events,[])


if __name__ == '__main__':
    unittest.main()
