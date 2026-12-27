"""Build the current stable PyPI version using its release-tag checksum."""

import json
import os
import re
import subprocess
import sys
import urllib.request

with urllib.request.urlopen(
    "https://pypi.org/pypi/c2puml/json", timeout=30
) as response:
    version = json.load(response)["info"]["version"]
if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", version):
    raise ValueError(f"Expected a stable version, got {version!r}")
tag = f"refs/tags/v{version}"
subprocess.run(["git", "fetch", "--depth=1", "--no-tags", "origin", tag], check=True)
checksums = subprocess.check_output(["git", "show", "FETCH_HEAD:SHA256SUMS"], text=True)
name = f"c2puml-{version}-py3-none-any.whl"
digest = next(
    line.split()[0] for line in checksums.splitlines() if line.split()[-1] == name
)
subprocess.run(
    [sys.executable, "prepare-runtime.py"],
    check=True,
    env=dict(os.environ, STUDIO_VERSION=version, STUDIO_WHEEL_SHA256=digest),
)
