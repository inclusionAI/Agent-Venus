"""Build a Windows x64 or ARM64 offline release on a Python 3.12+ host with pip.

Only the build host downloads files. The installer uses the bundled interpreter,
uv executable and hashed wheels, with network access explicitly disabled.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent.parent
PYTHON_VERSION = '3.12.16'
PYTHON_BUILD = '20261110'
UV_VERSION = '0.13.8'
ARCHITECTURES = {
    'x64': {'triple': 'x86_64-pc-windows-msvc', 'wheel': 'win_amd64', 'machine': 0x8664},
    'arm64': {'triple': 'aarch64-pc-windows-msvc', 'wheel': 'win_arm64', 'machine': 0xAA64},
}


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(*args):
    subprocess.run([str(arg) for arg in args], check=True, cwd=ROOT)


def check_executable(path, machine):
    with path.open('rb') as source:
        header = source.read(64)
        if header[:2] != b'MZ' or len(header) < 64:
            raise ValueError(f'Not a Windows executable: {path}')
        source.seek(struct.unpack_from('<I', header, 60)[0])
        pe = source.read(6)
        if pe[:4] != b'PE\0\0' or struct.unpack_from('<H', pe, 4)[0] != machine:
            raise ValueError(f'Wrong Windows executable architecture: {path}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arch', choices=ARCHITECTURES, default='x64')
    parser.add_argument('--index-url', default='https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple')
    parser.add_argument('--python-url', help='Override the standalone Python archive URL')
    parser.add_argument('--python-archive', type=Path, help='Use an already downloaded standalone Python archive')
    args = parser.parse_args()
    arch = ARCHITECTURES[args.arch]
    archive_name = f'cpython-{PYTHON_VERSION}+{PYTHON_BUILD}-{arch["triple"]}-install_only_stripped.tar.gz'
    python_url = args.python_url or f'https://releases.astral.sh/github/python-build-standalone/releases/download/{PYTHON_BUILD}/{archive_name}'
    if sys.version_info < (3, 12):
        parser.error('The build host requires Python 3.12+ (safe tar extraction).')
    run(sys.executable, ROOT/'scripts/package-release.py')
    version = json.loads((ROOT/'manifest.json').read_text())['version']
    output = ROOT/'dist'/f'venus-browser-agent-{version}-windows-{args.arch}-offline.zip'
    with tempfile.TemporaryDirectory(prefix='venus-offline-', dir=ROOT/'dist') as temp:
        staging = Path(temp)
        release = staging/'release'
        with zipfile.ZipFile(ROOT/'dist'/f'venus-browser-agent-{version}.zip') as bundle:
            bundle.extractall(release)
        offline = release/'offline'
        wheels = offline/'wheels'
        wheels.mkdir(parents=True)
        archive = args.python_archive
        if archive is None:
            cache = ROOT/'.build/offline-downloads'
            cache.mkdir(parents=True, exist_ok=True)
            archive = cache/archive_name
            if not archive.exists():
                print(f'Downloading Windows Python: {python_url}', flush=True)
                partial = archive.with_suffix('.partial')
                with urllib.request.urlopen(python_url, timeout=60) as response, partial.open('wb') as target:
                    shutil.copyfileobj(response, target)
                partial.replace(archive)
        with tarfile.open(archive) as bundle:
            bundle.extractall(offline, filter='data')
        if not (offline/'python/python.exe').is_file():
            raise RuntimeError('Expected python/python.exe in the Windows standalone archive')
        check_executable(offline/'python/python.exe', arch['machine'])
        check_executable(offline/'python/pythonw.exe', arch['machine'])
        run(sys.executable, '-m', 'pip', 'wheel', '--no-deps', '--index-url', args.index_url,
            '--wheel-dir', wheels, ROOT/'local-mcp')
        service_wheel, = wheels.glob('venus_local_mcp-*.whl')
        run(sys.executable, '-m', 'pip', 'download', '--index-url', args.index_url,
            '--dest', wheels, '--platform', arch['wheel'], '--python-version', '3.12',
            '--implementation', 'cp', '--abi', 'cp312', '--only-binary=:all:', service_wheel)
        uv_wheels = staging/'uv'
        run(sys.executable, '-m', 'pip', 'download', '--index-url', args.index_url,
            '--dest', uv_wheels, '--platform', arch['wheel'], '--python-version', '3.12',
            '--only-binary=:all:', '--no-deps', f'uv=={UV_VERSION}')
        uv_wheel, = uv_wheels.glob('*.whl')
        with zipfile.ZipFile(uv_wheel) as bundle:
            executable, = [name for name in bundle.namelist() if name.endswith('/uv.exe')]
            (offline/'uv.exe').write_bytes(bundle.read(executable))
            # Preserve uv's distribution licenses alongside the executable.
            for name in bundle.namelist():
                if '/licenses/' in name and not name.endswith('/'):
                    target = offline/'licenses'/'uv'/Path(name).name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(bundle.read(name))
        check_executable(offline/'uv.exe', arch['machine'])
        requirements = []
        packages = []
        for wheel in sorted(wheels.glob('*.whl')):
            name, package_version = wheel.name.split('-')[:2]
            digest = sha256(wheel)
            requirements.append(f'{name}=={package_version} --hash=sha256:{digest}')
            packages.append({'name': name, 'version': package_version, 'wheel': wheel.name, 'sha256': digest})
        (offline/'requirements.txt').write_text('\n'.join(requirements)+'\n', encoding='utf-8')
        # Hash every payload file before publishing; installation verifies this
        # before stopping an existing service or replacing its interpreter.
        manifest = {'format': 1, 'platform': f'windows-{args.arch}', 'python_version': PYTHON_VERSION,
                    'python_archive_sha256': sha256(archive), 'uv_version': UV_VERSION,
                    'packages': packages, 'files': {
                        path.relative_to(offline).as_posix(): sha256(path)
                        for path in sorted(offline.rglob('*')) if path.is_file()}}
        (offline/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
        (release/'OFFLINE-INSTALL.txt').write_text(
            f'Windows {args.arch} offline installer\n\nExtract the entire archive. Open PowerShell in that folder and run\n'
            'powershell -NoProfile -ExecutionPolicy Bypass -File .\\install.ps1\n'
            'Keep the offline folder beside install.ps1. No Python or uv download is required.\n'
            'Copy the service URL and connection token into the extension settings after installation.\n'
            'Installation is offline; model API calls and browsing still need network access.\n', encoding='utf-8')
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as bundle:
            for path in sorted(release.rglob('*')):
                if path.is_file():
                    bundle.write(path, path.relative_to(release).as_posix())
        output.with_suffix('.zip.sha256').write_text(f'{sha256(output)}  {output.name}\n')
        print(f'Offline release: {output}\nSize: {output.stat().st_size / 1024**2:.1f} MiB', flush=True)


if __name__ == '__main__':
    main()
