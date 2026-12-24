"""Copy loadable extension files from a source checkout or extracted release."""
from pathlib import Path
import shutil
import sys


def copy_extension(source, destination):
    source, destination = Path(source), Path(destination)
    root = source/'extension' if (source/'extension/manifest.json').is_file() else source
    if not (root/'manifest.json').is_file():
        raise ValueError('No Chrome extension manifest found in the source or release')
    files = [root/name for name in ['manifest.json','service-worker.js','sidepanel.html',
                                     'sidepanel.js','sidepanel.css','page-assistant.js']]
    for folder in ['src','assets','config','prompts']:
        files.extend(p for p in (root/folder).rglob('*') if p.is_file() and not p.name.endswith('.local.json'))
    for file in files:
        target = destination/file.relative_to(root)
        target.parent.mkdir(parents=True,exist_ok=True)
        if file.resolve()!=target.resolve():shutil.copy2(file,target)
    return destination


if __name__=='__main__':
    print('Extension: '+str(copy_extension(sys.argv[1],Path(sys.argv[2])/'extension')))
