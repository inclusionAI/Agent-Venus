"""Shared discovery for review_file and the pre-service installation check (stdlib only)."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

POPPLER = ('pdfinfo', 'pdftotext', 'pdftoppm')
LANGUAGES = ('eng', 'chi_sim')


def find_tool(name):
    # LaunchAgents do not normally inherit the user's interactive shell PATH.
    if platform.system() == 'Darwin':
        folders = ['/opt/homebrew/bin', '/usr/local/bin']
        if name == 'soffice':
            folders += [str(base/'LibreOffice.app/Contents/MacOS')
                        for base in (Path('/Applications'), Path.home()/'Applications')]
        path = shutil.which(name, path=os.pathsep.join(folders))
        if path:
            return path
    return shutil.which(name)


def missing_tools(*, full=False):
    missing = set()
    if not all(find_tool(name) for name in POPPLER):
        missing.add('Poppler')
    if not full:
        return missing
    if not (find_tool('libreoffice') or find_tool('soffice')):
        missing.add('LibreOffice')
    ocr = find_tool('tesseract')
    languages = set()
    if ocr:
        try:
            result = subprocess.run([ocr, '--list-langs'], capture_output=True, text=True,
                                    timeout=15, check=True)
            languages.update((result.stdout + '\n' + result.stderr).splitlines())
        except (OSError, subprocess.SubprocessError):
            missing.add('Tesseract')
    else:
        missing.add('Tesseract')
    return missing.union(set(LANGUAGES) - languages)


def run(command, env=None):
    print('+', *command, flush=True)
    try:
        subprocess.run(command, check=True, env=env)
        return True
    except (OSError, subprocess.CalledProcessError) as error:
        print(f'Command failed / 命令执行失败: {error}', file=sys.stderr)
        return False


def install_homebrew(source, env):
    print('Homebrew is missing / 未找到 Homebrew，将启动安装程序，请按提示确认。', flush=True)
    with tempfile.TemporaryDirectory(prefix='venus-brew-') as tmp:
        script = Path(tmp)/'install.sh'
        if source == 'china' and run(['git', 'clone', '--depth=1',
                'https://mirrors.tuna.tsinghua.edu.cn/git/homebrew/install.git', tmp], env):
            return run(['/bin/bash', str(script)], env)
        # Download to a file so that an incomplete response cannot be executed.
        if run(['curl', '--proto', '=https', '--retry', '2', '--max-time', '120', '-fsSL',
                'https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh',
                '-o', str(script)], env):
            return run(['/bin/bash', str(script)], env)
        return False


def install_mac(missing, source):
    env = os.environ.copy()
    if source == 'china':
        env.setdefault('HOMEBREW_API_DOMAIN', 'https://mirrors.ustc.edu.cn/homebrew-bottles/api')
        env.setdefault('HOMEBREW_BOTTLE_DOMAIN', 'https://mirrors.ustc.edu.cn/homebrew-bottles')
    brew = find_tool('brew')
    if not brew:
        if source == 'china':
            env.setdefault('HOMEBREW_BREW_GIT_REMOTE', 'https://mirrors.tuna.tsinghua.edu.cn/git/homebrew/brew.git')
        if not install_homebrew(source, env):
            return
        brew = find_tool('brew')
        if not brew:
            return
    if 'LibreOffice' in missing:
        run([brew, 'install', '--cask', 'libreoffice'], env)
    if 'Poppler' in missing:
        run([brew, 'install', 'poppler'], env)
    if 'Tesseract' in missing or 'eng' in missing:
        run([brew, 'install', 'tesseract'], env)
    if 'chi_sim' in missing:
        run([brew, 'install', 'tesseract-lang'], env)


def install_linux(missing):
    apt = shutil.which('apt-get')
    if not apt:
        print('No APT / 请用系统包管理器安装缺失的工具:', ', '.join(sorted(missing)), file=sys.stderr)
        return
    packages = []
    if 'LibreOffice' in missing:
        packages.extend(['libreoffice-writer', 'libreoffice-impress'])
    if 'Poppler' in missing:
        packages.append('poppler-utils')
    if 'Tesseract' in missing:
        packages.append('tesseract-ocr')
    if 'eng' in missing:
        packages.append('tesseract-ocr-eng')
    if 'chi_sim' in missing:
        packages.append('tesseract-ocr-chi-sim')
    prefix = [] if os.geteuid() == 0 else ['sudo']
    if not run([*prefix, apt, 'install', '-y', *packages]):
        print('Check APT sources and permissions / 请检查 APT 软件源与权限，可先运行 sudo apt-get update。', file=sys.stderr)


def main(source, mode='auto'):
    full = mode == 'required'
    missing = missing_tools(full=full)
    if missing:
        print('Missing document tools / 准备补装文档工具（可能需要管理员权限）:',
              ', '.join(sorted(missing)), flush=True)
        system = platform.system()
        if system == 'Darwin':
            install_mac(missing, source)
        elif system == 'Linux':
            install_linux(missing)
        missing = missing_tools(full=full)
    if missing:
        print('Document support incomplete / 文档功能不完整，仍缺少:', ', '.join(sorted(missing)),
              '\nFix the dependencies and rerun sh install.sh / 补齐后可重新运行 sh install.sh。', file=sys.stderr)
        return 1
    print('Document tools detected / 已检测到', 'Poppler, LibreOffice, Tesseract (eng, chi_sim)' if full else 'Poppler')
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
