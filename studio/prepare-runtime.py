"""Stage a self-contained Pyodide worker using a verified c2puml release wheel."""

import hashlib
import json
import os
import shutil
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULES = HERE / "node_modules"
PYODIDE = MODULES / "pyodide"
PIN = json.loads((HERE / "wheel.json").read_text(encoding="utf-8"))
VERSION = os.getenv("STUDIO_VERSION", PIN["version"])
CHECKSUM = os.getenv("STUDIO_WHEEL_SHA256", PIN["sha256"])


def download(url):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=45) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def fetch(url, target, digest):
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
        return
    data = download(url)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Checksum mismatch for {target.name}")
    target.write_bytes(data)


def package(destination):
    metadata = json.loads(download(f"https://pypi.org/pypi/c2puml/{VERSION}/json"))
    filename = f"c2puml-{VERSION}-py3-none-any.whl"
    wheel = next(item for item in metadata["urls"] if item["filename"] == filename)
    if wheel["yanked"] or not wheel["url"].startswith(
        "https://files.pythonhosted.org/"
    ):
        raise ValueError(f"Unexpected or yanked release: {filename}")
    fetch(wheel["url"], destination / "c2puml.zip", CHECKSUM)


def prepare(destination):
    destination.mkdir(parents=True, exist_ok=True)
    for file in (HERE / "runtime").iterdir():
        if file.suffix in {".py", ".js"}:
            shutil.copyfile(file, destination / file.name)
    for name in [
        "pyodide.mjs",
        "pyodide.asm.mjs",
        "pyodide.asm.wasm",
        "pyodide-lock.json",
        "python_stdlib.zip",
    ]:
        shutil.copyfile(PYODIDE / name, destination / name)
    for library in ["web-tree-sitter", "tree-sitter-c"]:
        for extension in ["wasm", "js"] if library == "web-tree-sitter" else ["wasm"]:
            name = f"{library}.{extension}"
            shutil.copyfile(MODULES / library / name, destination / name)
        shutil.copyfile(
            MODULES / library / "LICENSE", destination / f"{library}-LICENSE.txt"
        )
    release = json.loads((PYODIDE / "package.json").read_text())["version"]
    packages = json.loads((PYODIDE / "pyodide-lock.json").read_text())["packages"]
    with ThreadPoolExecutor(max_workers=4) as executor:
        tasks = [executor.submit(package, destination)]
        for key in ["jinja2", "markupsafe", "pyyaml"]:
            name = packages[key]["file_name"]
            url = f"https://cdn.jsdelivr.net/pyodide/v{release}/full/{name}"
            tasks.append(
                executor.submit(fetch, url, destination / name, packages[key]["sha256"])
            )
        for task in tasks:
            task.result()
    print(f"Verified c2puml {VERSION} and staged Pyodide {release} in {destination}")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "dist" / "runtime")
