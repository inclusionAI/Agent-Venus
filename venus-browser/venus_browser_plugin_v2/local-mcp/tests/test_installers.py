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
        for name in ['sh', 'mkdir', 'dirname', 'mktemp', 'rm', 'mv', 'chmod', 'cat']:
            (self.bin/name).symlink_to(shutil.which(name))
        self.stub = self.root/'stub'
        self.stub.write_text(f'#!{sys.executable}\n'+r'''
import json, os, pathlib, shlex, sys
args = sys.argv[1:]
name = pathlib.Path(sys.argv[0]).name
root = pathlib.Path(os.environ['FIXTURE_ROOT'])
with (root/'commands.jsonl').open('a') as log:
    log.write(json.dumps({'name':name,'args':args,'env':{key:os.environ.get(key) for key in
        ['UV_DEFAULT_INDEX','UV_INDEX_URL','UV_DOWNLOAD_URL','UV_PYTHON_INSTALL_MIRROR','PIP_INDEX_URL','PIP_TARGET']}})+'\n')
if name == 'curl':
    out = pathlib.Path(args[args.index('-o')+1])
    url = args[args.index('-o')-1]
    if os.environ.get('FIXTURE_ALL_SOURCES_FAIL'): sys.exit(22)
    if 'mirrors.ustc.edu.cn' in url:
        if os.environ.get('FIXTURE_INSTALLER_FAIL'): sys.exit(22)
        if os.environ.get('FIXTURE_BINARY_FAIL'):
            out.write_text('echo "curl: (56) HTTP 403" >&2\nexit 56\n')
            sys.exit(0)
    if url.endswith('.whl'):
        out.write_text('mock wheel')
        sys.exit(0)
    # A trusted local fixture stands in for the downloaded uv installer.
    out.write_text('"'+sys.executable+'" - <<\'BOOT\'\n'
        'import os, pathlib, shutil\n'
        'dst=pathlib.Path(os.environ["UV_INSTALL_DIR"])/"uv"\n'
        'dst.parent.mkdir(parents=True,exist_ok=True)\n'
        'shutil.copy2(pathlib.Path(os.environ["FIXTURE_ROOT"])/"stub",dst)\n'
        'BOOT\n')
elif name == 'uname':
    print('Darwin' if args[0]=='-s' else os.environ.get('FIXTURE_ARCH','arm64'))
elif name == 'shasum':
    assert args==['-a','256'] and sys.stdin.read()=='mock wheel'
    print(os.environ.get('FIXTURE_HASH','8603bb902e578463c50c3ddd4ee376ba4172ccdf4979787f8948747d1bb0e18b')+'  -')
elif name == 'unzip':
    assert args[0]=='-p' and args[2] in ('uv-0.9.5.data/scripts/uv','uv-0.9.5.data/scripts/uvx')
    sys.stdout.buffer.write((root/'stub').read_bytes())
elif name == 'uv':
    if args[:2] == ['python','find']:
        if os.environ.get('FIXTURE_PYTHON_PRESENT')=='1' or (root/'python-ready').exists():
            print(sys.executable)
            sys.exit(0)
        sys.exit(1)
    if args[:2] == ['python','install']:
        if os.environ.get('FIXTURE_DOWNLOAD_FAIL') == '1': sys.exit(7)
        if os.environ.get('FIXTURE_MIRRORS_FAIL') and os.environ.get('UV_PYTHON_INSTALL_MIRROR'): sys.exit(7)
        (root/'python-ready').touch()
    elif args[:2] == ['pip','install']:
        if os.environ.get('FIXTURE_MIRRORS_FAIL') and os.environ.get('UV_DEFAULT_INDEX') != 'https://pypi.org/simple': sys.exit(7)
    elif args[0] == 'venv':
        folder=pathlib.Path(args[-1])/'bin';folder.mkdir(parents=True,exist_ok=True)
        for executable in ['python','venus-mcp-service']:
            target=folder/executable
            if not target.exists(): target.symlink_to(root/'stub')
    elif args[0] == '--version': print('uv fixture')
elif name.startswith('python3'):
    if args[:2]==['-I','-c']:
        assert '(3, 11)' in args[2] and 'ensurepip' in args[2]
        sys.exit(int(name==os.environ.get('FIXTURE_OLD_PYTHON')))
    assert args[:3]==['-I','-m','venv']
    folder=pathlib.Path(args[-1])/'bin'
    folder.mkdir(parents=True)
    if os.environ.get('FIXTURE_VENV_FAIL'):sys.exit(1)
    (folder/'python').symlink_to(root/'stub')
elif name=='python' and args[:1]==['-I']:
    if args[1:3]==['-m','ensurepip']:
        (root/'pip-ready').touch()
    elif args[1:3]==['-m','pip']:
        if args[-1]=='--version':
            if os.environ.get('FIXTURE_NO_PIP') and not (root/'pip-ready').exists():sys.exit(1)
        else:
            assert 'install' in args and '--require-virtualenv' in args
            if os.environ.get('FIXTURE_MIRRORS_FAIL') and os.environ.get('PIP_INDEX_URL')!='https://pypi.org/simple':sys.exit(7)
            target=pathlib.Path(sys.argv[0]).parent/'venus-mcp-service'
            if not target.exists():target.symlink_to(root/'stub')
    elif args[1].endswith('document_tools.py'):
        os.execv(sys.executable,[sys.executable,*args])
elif name == 'python' and args[:2] != ['-m','venus_mcp.installation']:
    os.execv(sys.executable,[sys.executable,*args])
''')
        self.stub.chmod(0o755)
        for name in ['curl','uname','shasum','unzip']:
            (self.bin/name).symlink_to(self.stub)

    def run_install(self, *, cached_uv=False, running=False, **overrides):
        if cached_uv:
            target=self.install/'bin/uv';target.parent.mkdir(parents=True)
            shutil.copy2(self.stub,target)
        if running:
            target=self.install/'venv/bin/venus-mcp-service';target.parent.mkdir(parents=True)
            target.symlink_to(self.stub)
        env={key:value for key,value in os.environ.items() if not key.startswith(('UV_', 'VENUS_', 'PIP_'))}
        env.update(PATH=str(self.bin), FIXTURE_ROOT=str(self.root), VENUS_INSTALL_DIR=str(self.install))
        env.update(overrides)
        result=subprocess.run(['sh',str(ROOT/'install.sh'),'--port','38765'],env=env,text=True,capture_output=True)
        events=[json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []
        return result,events

    def test_local_python_uses_private_pip_and_retries_only_the_default_mirror(self):
        (self.bin/'python3').symlink_to(self.stub)
        result,events=self.run_install(FIXTURE_MIRRORS_FAIL='1',PIP_TARGET='/ignore/this')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Skipping document tools',result.stdout)
        self.assertFalse(any('document_tools.py' in str(e['args']) for e in events))
        self.assertFalse(any(e['name'] in ('curl','uv') for e in events))
        create,=[e for e in events if e['args'][:3]==['-I','-m','venv']]
        self.assertEqual(create['args'][-1],str(self.install/'venv'))
        installs=[e for e in events if e['name']=='python' and 'install' in e['args']]
        self.assertEqual([e['env']['PIP_INDEX_URL'] for e in installs],
                         ['https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple','https://pypi.org/simple'])
        self.assertTrue(all(e['env']['PIP_TARGET'] is None for e in installs))
        self.assertTrue(any(e['name']=='venus-mcp-service' and e['args'][0]=='install' for e in events))

    def test_versioned_python_after_old_python3_respects_custom_pip_index(self):
        for name in ('python3','python3.12'):
            (self.bin/name).symlink_to(self.stub)
        result,events=self.run_install(FIXTURE_OLD_PYTHON='python3',PIP_INDEX_URL='https://private.test/simple',
                                       FIXTURE_MIRRORS_FAIL='1')
        self.assertNotEqual(result.returncode,0)
        self.assertFalse(any(e['name'] in ('curl','uv') for e in events))
        self.assertTrue(any(e['name']=='python3.12' and 'venv' in e['args'] for e in events))
        install,=[e for e in events if 'install' in e['args']]
        self.assertEqual(install['env']['PIP_INDEX_URL'],'https://private.test/simple')

    def test_existing_unseeded_environment_bootstraps_pip_without_uv(self):
        folder=self.install/'venv/bin'
        folder.mkdir(parents=True)
        for name in ('python','venus-mcp-service'):
            (folder/name).symlink_to(self.stub)
        result,events=self.run_install(FIXTURE_NO_PIP='1',UV_INDEX_URL='https://private.test/simple')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(any(e['name'] in ('curl','uv') or 'venv' in e['args'] for e in events))
        self.assertTrue((self.root/'pip-ready').exists())
        install,=[e for e in events if e['name']=='python' and 'install' in e['args']]
        self.assertEqual(install['env']['PIP_INDEX_URL'],'https://private.test/simple')
        self.assertEqual([e['args'][0] for e in events if e['name']=='venus-mcp-service'],['stop','install'])

    def test_broken_venv_support_falls_back_to_uv(self):
        (self.bin/'python3').symlink_to(self.stub)
        result,events=self.run_install(FIXTURE_VENV_FAIL='1')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(any(e['args'][:2]==['python','install'] for e in events))
        self.assertTrue(any(e['name']=='uv' and e['args'][:2]==['pip','install'] for e in events))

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

    def test_apple_silicon_binary_403_uses_verified_tuna_wheel(self):
        result,events=self.run_install(FIXTURE_BINARY_FAIL='1')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("HTTP 403",result.stderr)
        urls=[e['args'][e['args'].index('-o')-1] for e in events if e['name']=='curl']
        self.assertEqual(len(urls),2)
        self.assertIn('mirrors.tuna.tsinghua.edu.cn',urls[1])
        self.assertTrue(urls[1].endswith('macosx_11_0_arm64.whl'))
        names=[e['name'] for e in events]
        self.assertLess(names.index('shasum'),names.index('unzip'))
        self.assertTrue((self.install/'bin/uvx').exists())
        self.assertFalse(list((self.install/'bin').glob('.uv-stage.*')))

    def test_installer_403_and_intel_checksum_mismatch_use_clean_official_source(self):
        result,events=self.run_install(FIXTURE_INSTALLER_FAIL='1',FIXTURE_ARCH='x86_64',FIXTURE_HASH='bad')
        self.assertEqual(result.returncode,0,result.stderr)
        downloads=[e for e in events if e['name']=='curl']
        self.assertEqual(len(downloads),3)
        self.assertIn('macosx_10_12_x86_64.whl',str(downloads[1]['args']))
        self.assertIn('SHA-256',result.stderr)
        self.assertFalse(any(e['name']=='unzip' for e in events))
        self.assertIn('https://astral.sh/uv/0.9.5/install.sh',downloads[-1]['args'])
        self.assertIsNone(downloads[-1]['env']['UV_DOWNLOAD_URL'])

    def test_all_uv_sources_fail_without_damaging_cached_installation(self):
        result,events=self.run_install(cached_uv=True,running=True,FIXTURE_ALL_SOURCES_FAIL='1')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(sum(e['name']=='curl' for e in events),3)
        self.assertEqual((self.install/'bin/uv').read_bytes(),self.stub.read_bytes())
        self.assertFalse(list((self.install/'bin').glob('.uv-stage.*')))
        self.assertFalse(any(e['name']=='venus-mcp-service' for e in events))

    def test_python_and_dependency_mirrors_retry_independently(self):
        result,events=self.run_install(FIXTURE_MIRRORS_FAIL='1')
        self.assertEqual(result.returncode,0,result.stderr)
        python=[e['env']['UV_PYTHON_INSTALL_MIRROR'] for e in events if e['args'][:2]==['python','install']]
        self.assertIn('mirrors.ustc.edu.cn',python[0])
        self.assertEqual(python[1:],[None])
        indexes=[e['env']['UV_DEFAULT_INDEX'] for e in events if e['args'][:2]==['pip','install']]
        self.assertEqual(indexes,['https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple','https://pypi.org/simple'])

    def test_custom_uv_download_does_not_fall_back(self):
        result,events=self.run_install(UV_DOWNLOAD_URL='https://private.test/uv',FIXTURE_BINARY_FAIL='1')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(sum(e['name']=='curl' for e in events),1)

    def test_custom_python_mirror_does_not_fall_back(self):
        result,events=self.run_install(UV_PYTHON_INSTALL_MIRROR='https://private.test/python',FIXTURE_MIRRORS_FAIL='1')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(sum(e['args'][:2]==['python','install'] for e in events),1)

    def test_custom_pypi_index_does_not_fall_back(self):
        result,events=self.run_install(cached_uv=True,FIXTURE_PYTHON_PRESENT='1',
                                       UV_DEFAULT_INDEX='https://private.test/simple',FIXTURE_MIRRORS_FAIL='1')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(sum(e['args'][:2]==['pip','install'] for e in events),1)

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

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux PATH fixture')
    def test_required_document_tools_failure_does_not_stop_running_service(self):
        result,events=self.run_install(cached_uv=True,running=True,VENUS_DOCUMENT_TOOLS='required')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Document support incomplete',result.stderr)
        self.assertFalse(any(e['name']=='venus-mcp-service' for e in events))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux PATH fixture')
    def test_optional_tools_failure_warns_and_keeps_mcp_available(self):
        result,events=self.run_install(cached_uv=True,VENUS_DOCUMENT_TOOLS='auto')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Warning: Document support incomplete',result.stderr)
        self.assertTrue(any(e['name']=='venus-mcp-service' and e['args'][0]=='install' for e in events))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux PATH fixture')
    def test_opt_in_document_install_runs_before_service_restart_and_rechecks(self):
        for name in ['sudo','apt-get']:
            tool=self.bin/name
            tool.write_text(f'#!{sys.executable}\n'+r'''
import json, os, pathlib, sys
root=pathlib.Path(os.environ['FIXTURE_ROOT'])
with (root/'commands.jsonl').open('a') as log:
    log.write(json.dumps(dict(name='apt',args=sys.argv[1:]))+'\n')
for name in ('pdfinfo','pdftotext','pdftoppm'):
    target=root/'bin'/name
    target.write_text('#!/bin/sh\nexit 0\n')
    target.chmod(0o755)
''')
            tool.chmod(0o755)
        result,events=self.run_install(cached_uv=True,running=True,VENUS_DOCUMENT_TOOLS='auto')
        self.assertEqual(result.returncode,0,result.stderr)
        apt=next(e for e in events if e['name']=='apt')
        self.assertNotIn('libreoffice-writer',apt['args'])
        self.assertNotIn('libreoffice-impress',apt['args'])
        self.assertFalse(any(arg.startswith('tesseract') for arg in apt['args']))
        self.assertIn('poppler-utils',apt['args'])
        self.assertLess(events.index(apt),next(i for i,e in enumerate(events) if e['name']=='venus-mcp-service'))
        self.assertIn('Document tools detected',result.stdout)


if __name__ == '__main__':
    unittest.main()
