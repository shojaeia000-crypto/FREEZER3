from hashlib import sha1, sha256
from zipfile import ZipFile
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
REVISION = "c2e03f26442ab2e4b9e14c3919a85eede2f86d84"
BASE_URL = f"https://raw.githubusercontent.com/dkaraush/tinyasr/{REVISION}/"

# Git blob IDs from the pinned upstream tree.
ASSETS = {
    "models/en-ru-uk.tzf.gz": "b3c9fc7d8f0270eaeae847dfb85d43e81450308f",
    "LICENSE": "d645695673349e3947e8e5ae42332d0ac3164cd7",
    "models/fa.tzf.gz": "548616f1c77cf1bc24e23b851b1d4f83310f2871",
    "models/silero_vad.onnx.gz": "a7c248644718ed29544de783889463a292995045",
    "models/tinypar.tpar.gz": "32979b5bb15f2d83da7d5de3a78cd2c402d41011",
    "web/index.html": "efb6d7c62e93de530b6ba64eb238e9cb5e3d73a7",
    "web/tinyasr-mt-relaxed.wasm": "73ddc9a3d1deb992bb314df7c49184f2355aa40d",
    "web/tinyasr-mt.wasm": "990976b140cce393a5a80980085a74293c1fc86e",
    "web/tinyasr-relaxed.wasm": "3d6aa0b1d14b37eb779ebe31992eedd6fef8f47e",
    "web/tinyasr.wasm": "6c9551ff018670cd817e98622a7c37583d1b3834",
}


def git_blob_id(data):
    digest = sha1()
    digest.update(f"blob {len(data)}\0".encode("ascii"))
    digest.update(data)
    return digest.hexdigest()


def setup():
    for name, expected in ASSETS.items():
        path = ROOT / "TinyASR" / name
        if path.is_file() and git_blob_id(path.read_bytes()) == expected:
            print(f"Verified {name}")
            continue
        print(f"Downloading {name}", flush=True)
        with urlopen(BASE_URL + name, timeout=60) as response:
            data = response.read()
        if git_blob_id(data) != expected:
            raise RuntimeError(f"File does not match the pinned release: {name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_bytes(data)
        temp.replace(path)


if __name__ == "__main__":
    setup()
