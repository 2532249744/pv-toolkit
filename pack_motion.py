"""Package the MotionKit add-on. No Blender installation needed."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import argparse

ROOT = Path(__file__).resolve().parent
ADDONS = (("motionkit", "MotionKit.zip"),)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    dest = parser.parse_args().out.resolve()
    for name, archive in ADDONS:
        if not (ROOT / "动作工具" / name / "__init__.py").is_file():
            parser.error(f"Missing add-on {name}")
        if (dest / archive).exists():
            parser.error(f"File exists. Select a new --out folder for {archive}")
    dest.mkdir(parents=True, exist_ok=True)
    for name, archive in ADDONS:
        folder = ROOT / "动作工具" / name
        with ZipFile(dest / archive, "x", compression=ZIP_DEFLATED) as out:
            out.write(ROOT / 'LICENSE', f'{name}/LICENSE')
            for source in ('__init__.py', 'core.py', 'hair.py', 'natural.py', 'performance.py'):
                f = folder / source
                if f.is_symlink() or f.resolve().parent != folder.resolve():
                    parser.error(f"Linked file {source}")
                out.write(f, f'{name}/{source}')
        print(dest / archive)

if __name__ == "__main__":
    main()
