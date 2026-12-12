"""Download a verified public GGUF and CPU runtime into this checkout."""
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from zipfile import ZipFile
import os
import argparse
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from beta.models import ModelCatalog
from helpers.mtp_backend import STARTER_RUNTIME_DIR
from helpers.persistent_lock import PersistentLock

RUNTIME_URL = ("https://github.com/ggml-org/llama.cpp/releases/download/"
               "b13043/llama-b13043-bin-win-cpu-x64.zip")
RUNTIME_SIZE = 25_633_911
RUNTIME_HASH = "cda6bd83045242f4d1490bc7ff7bf44720db61e71175d23a67c7a86cc5d57886"

MODELS = {
    "1": ("Qwen2.5 0.5B Instruct", "0.5B",
          "9217f5db79a29953eb74d5343926648285ec7e67", 491_400_032,
          "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"),
    "2": ("Qwen2.5 1.5B Instruct", "1.5B",
          "91cad51170dc346986eccefdc2dd33a9da36ead9", 1_117_320_736,
          "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"),
}


def download(url, destination, size, checksum):
    if destination.exists():
        with destination.open("rb") as existing:
            if destination.stat().st_size == size and file_digest(existing, "sha256").hexdigest() == checksum:
                print(f"Using verified {destination.name}.")
                return
        raise ValueError(f"{destination.name} already exists with different contents. Move it before retrying.")
    digest = sha256()
    received = 0
    next_update = 0
    partial = destination.with_suffix(destination.suffix + ".part")
    print(f"Downloading {destination.name} ({size / 1_000_000:.0f} MB)...", flush=True)
    try:
        request = Request(url, headers={"User-Agent": "V6-Classic-Setup/1.0"})
        with urlopen(request, timeout=60) as response, partial.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                received += len(chunk)
                if received > size:
                    raise ValueError("Download exceeded its expected size.")
                digest.update(chunk)
                output.write(chunk)
                if time.monotonic() >= next_update:
                    print(f"  {received * 100 // size}%", flush=True)
                    next_update = time.monotonic() + 3
        if received != size or digest.hexdigest() != checksum:
            raise ValueError("The download was incomplete or failed its SHA-256 check.")
        # On Windows rename fails instead of replacing an existing model.
        partial.rename(destination)
        print("  Download verified.", flush=True)
    finally:
        partial.unlink(missing_ok=True)


def install_runtime(root):
    runtime = root / STARTER_RUNTIME_DIR
    if (runtime / "llama-server.exe").is_file():
        return
    if runtime.exists():
        raise ValueError(f"Move the incomplete {STARTER_RUNTIME_DIR} directory before retrying.")
    runtime.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="starter-", dir=runtime.parent) as staging:
        staging = Path(staging)
        archive = staging / "llama-cpu.zip"
        download(RUNTIME_URL, archive, RUNTIME_SIZE, RUNTIME_HASH)
        binaries = staging / "bin"
        binaries.mkdir()
        with ZipFile(archive) as package:
            for item in package.infolist():
                name = Path(item.filename).name
                if item.is_dir() or (Path(name).suffix.lower() != ".dll" and name != "llama-server.exe"):
                    continue
                with package.open(item) as entry, (binaries / name).open("xb") as output:
                    shutil.copyfileobj(entry, output)
        if not (binaries / "llama-server.exe").is_file():
            raise ValueError("The verified runtime archive does not contain llama-server.exe.")
        binaries.rename(runtime)


def install_model(root, choice):
    title, variant, revision, size, checksum = MODELS[choice]
    filename = f"qwen2.5-{variant.lower()}-instruct-q4_k_m.gguf"
    url = f"https://huggingface.co/Qwen/Qwen2.5-{variant}-Instruct-GGUF/resolve/{revision}/{filename}"
    with PersistentLock(root / "data" / "beta" / "starter-setup.lock"):
        models = root / "models"
        models.mkdir(exist_ok=True)
        if not (models / filename).exists() and shutil.disk_usage(root).free < size + 150_000_000:
            raise ValueError("Free additional disk space for the model and CPU runtime before retrying.")
        install_runtime(root)
        path = models / filename
        download(url, path, size, checksum)
        catalog = ModelCatalog(root, root / "data" / "beta" / "models.json")
        item = catalog.record(path)
        if item["id"] in catalog.removed:
            catalog.register(path)
        catalog.select(item["id"])
        if item["id"] not in catalog.contexts:
            catalog.set_context(item["id"], 4096)
    print(f"{title} is ready. Launch V6 Classic and send a message. Restart V6 first if it was already open.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=MODELS, help="Install a model from the installer catalog")
    args = parser.parse_args()
    if sys.platform != "win32" or os.environ.get("PROCESSOR_ARCHITECTURE", "").upper() != "AMD64":
        print("This starter installer requires Windows x64.", file=sys.stderr)
        return 1
    try:
        choice = args.model
        if choice is None:
            print("\nDownload a text chat model")
            for key, (name, _, _, size, _) in MODELS.items():
                note = " (recommended first download)" if key == "1" else ""
                print(f"[{key}] {name} ({size / 1_000_000:.0f} MB){note}")
            print("[3] Back")
            choice = input("Choose a model: ").strip()
        while choice not in (*MODELS, "3"):
            choice = input("Choose 1, 2, or 3: ").strip()
        if choice == "3":
            return 0
        install_model(ROOT, choice)
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\nModel setup cancelled.", file=sys.stderr)
    except (OSError, ValueError) as error:
        print(f"Model setup failed: {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
