"""Build an installable Blender extension using only the reviewed source files."""
import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / '渲染器' / 'pv_character_studio'
FILES = (
    'blender_manifest.toml', '__init__.py', 'accents.py', 'character_focus.py',
    'contact.py', 'exposure.py', 'face.py', 'fringe.py', 'optics.py', 'pipeline.py',
    'portrait.py', 'postfx.py', 'quality.py', 'roles.py', 'studio.py', 'surfaces.py',
    'toonlight.py',
)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, default=ROOT / 'dist')
    target = p.parse_args().out.resolve() / 'pv_character_studio.zip'
    for name in FILES:
        f = SOURCE / name
        if not f.is_file() or f.is_symlink() or f.resolve().parent != SOURCE.resolve():
            p.error(f'Missing or linked file {name}')
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        p.error('Archive already exists. Select another --out directory.')
    with ZipFile(target, 'x', compression=ZIP_DEFLATED) as z:
        z.write(ROOT / 'LICENSE', 'LICENSE')
        for name in FILES:
            z.write(SOURCE / name, name)
    print(target)


if __name__ == '__main__':
    main()
