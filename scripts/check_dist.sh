#!/usr/bin/env bash
# Build the wheel from the sdist and verify the installed package in a clean CI environment.
set -euo pipefail
unpack=${1:?Usage: bash scripts/check_dist.sh NEW_DIRECTORY}
if compgen -G 'dist/*' >/dev/null; then
    echo 'Start with an empty dist directory to avoid mixing builds.' >&2
    exit 1
fi

mkdir "$unpack"
python -m build
python -m twine check --strict dist/*
tar -xzf dist/c2puml-*.tar.gz --strip-components=1 -C "$unpack"

# Include files under development while skipping ignored reports and caches.
git ls-files -z --cached --others --exclude-standard -- docs examples/autosar examples/controller scripts src/c2puml tests \
    LICENSE MANIFEST.in README.md main.py pyproject.toml requirements-dev.txt |
while IFS= read -r -d '' file; do
    if [[ -f "$file" ]]; then
        cmp "$file" "$unpack/$file"
    fi
done

python -m pip install dist/c2puml-*.whl
python -m pip check
python -I - <<'PY'
from importlib.metadata import distribution
import c2puml

installed = distribution("c2puml")
assert installed.locate_file("c2puml/__init__.py").samefile(c2puml.__file__)
assert installed.version == c2puml.__version__
assert installed.locate_file("c2puml/py.typed").is_file()
assert "ready()" in c2puml.convert("void ready(void) {}")
PY
python -I -m c2puml --version
c2puml --version
