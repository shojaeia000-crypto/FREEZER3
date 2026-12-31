from pathlib import Path
import subprocess
import sys

from setup_assets import ASSETS, setup


def build():
    if sys.platform != "win32":
        raise SystemExit("Build Freezer.exe on Windows.")
    setup()
    root = Path(__file__).resolve().parent
    data = [(root / "src" / file, ".") for file in ("engine.html", "engine.js", "pcm.js", "freezer.png")]
    data.extend((root / "TinyASR" / file, str(Path("TinyASR", file).parent)) for file in ASSETS)
    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
        "--exclude-module", "torch", "--exclude-module", "transformers", "--exclude-module", "tensorflow",
        "--exclude-module", "matplotlib", "--exclude-module", "scipy", "--exclude-module", "pandas",
        "--name", "Freezer", "--icon", str(root / "assets/freezer.ico"),
        "--distpath", str(root / "dist"), "--workpath", str(root / ".build/work"),
        "--specpath", str(root / ".build"),
    ]
    for source, destination in data:
        command.extend(("--add-data", f"{source}:{destination}"))
    subprocess.run([*command, str(root / "src/widget.py")], cwd=root, check=True)


if __name__ == "__main__":
    build()
