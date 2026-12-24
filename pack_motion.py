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
            for f in sorted(folder.rglob("*")):
                if f.is_file() and not f.is_symlink() and f.suffix in (".py", ".html"):
                    out.write(f, f.relative_to(folder.parent).as_posix())
        print(dest / archive)

if __name__ == "__main__":
    main()
