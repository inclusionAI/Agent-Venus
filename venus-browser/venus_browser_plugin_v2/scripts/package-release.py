"""Produce one self-contained source release; no credentials or development files."""
from pathlib import Path
import hashlib
import json
import zipfile
from runpy import run_path

root = Path(__file__).resolve().parent.parent
prompt_module = run_path(str(root/'scripts'/'sync-prompts.py'))['render']()
if (root/'src'/'prompt-templates.js').read_text() != prompt_module:
    raise SystemExit('Prompt templates are stale; run python3 scripts/sync-prompts.py')
version = json.loads((root/'manifest.json').read_text())['version']
out = root/'dist'
out.mkdir(exist_ok=True)
archive = out/f'venus-browser-agent-{version}.zip'
files = {'LICENSE': root.parent/'LICENSE', 'local-mcp/LICENSE': root/'local-mcp/LICENSE'}
for name in ['manifest.json','service-worker.js','sidepanel.html','sidepanel.js','sidepanel.css','page-assistant.js']:
    files['extension/'+name] = root/name
for folder in ['src','assets','config','prompts']:
    for path in (root/folder).rglob('*'):
        if path.is_file() and not path.name.endswith('.local.json'):
            files['extension/'+path.relative_to(root).as_posix()] = path
for path in (root/'local-mcp'/'venus_mcp').glob('*.py'):
    files[path.relative_to(root).as_posix()] = path
for name in ['local-mcp/pyproject.toml','install.sh','install.ps1','install-uv.ps1','install.bat','README.md','README_EN.md','harness-sync.json']:
    files[name] = root/name
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as bundle:
    for name,path in sorted(files.items()):
        bundle.write(path,name)
digest=hashlib.sha256(archive.read_bytes()).hexdigest()
archive.with_suffix('.zip.sha256').write_text(f'{digest}  {archive.name}\n')
print(f'{archive}\nSHA256 {digest}\n{len(files)} files')
