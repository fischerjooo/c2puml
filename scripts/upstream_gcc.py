"""Compiler checks for the four pinned source trees, run from their parent."""

import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def _run(*args):
    return subprocess.check_output(args, text=True, timeout=60)


def oracle(name: str, result) -> dict[str, tuple[set[str], set[str]]]:
    files = result.model.files
    if name == "lua":
        headers = ("lua.h", "lauxlib.h", "lualib.h")
        expected = set()
        for header in headers:
            text = _run("gcc", "-E", "-P", "-x", "c", Path("src", header))
            expected.update(
                re.findall(r"^extern [^;\n]*?\((lua\w+)\)\s*\(", text, re.MULTILINE)
            )
        actual = [fn.name for h in headers for fn in files[h].functions]
        if len(expected) != 154 or len(actual) != len(set(actual)):
            raise ValueError("Unexpected Lua API count or duplicate declarations")
        return {"public": (expected, set(actual))}

    with TemporaryDirectory() as tmp:
        if name == "sqlite":
            aux = Path(tmp, "api.txt")
            _run("gcc", "-x", "c", "-fsyntax-only", "-aux-info", aux, "src/sqlite3.h")
            pairs = re.findall(r"\*/ extern (.*?)\b(sqlite3_\w+) \(", aux.read_text())
            expected = {f"{fn}: {ret.strip()}" for ret, fn in pairs}
            actual = {
                f"{fn.name}: {fn.return_type}" for fn in files["sqlite3.h"].functions
            }
            if len(expected) != 291:
                raise ValueError(f"Unexpected SQLite GCC scope: {len(expected)}")
            return {"returns": (expected, actual)}

        flags = {"zlib": ["-DHAVE_UNISTD_H"], "nanopb": []}[name]
        symbols, definitions, headers, links = set(), set(), set(), set()
        for src in sorted(Path("src").glob("*.c")):
            obj = Path(tmp, "unit.o")
            _run("gcc", "-O0", *flags, "-c", src, "-o", obj)
            nm = _run("nm", "--defined-only", obj)
            deps = _run("gcc", *flags, "-MM", src)
            prefix = src.name + ":"
            symbols.update(prefix + fn for fn in re.findall(r" [tT] (\w+)", nm))
            definitions.update(
                prefix + fn.name
                for fn in files[src.name].functions
                if not fn.is_declaration
            )
            headers.update(
                prefix + Path(h).stem.upper() for h in deps.split() if h.endswith(".h")
            )
            diagram = result.diagrams[src.stem + ".puml"]
            links.update(
                prefix + h
                for h in re.findall(r" --> HEADER_(\w+) : <<include>>", diagram)
            )
        scope = len(symbols), len(headers)
        if scope != {"zlib": (152, 60), "nanopb": (78, 8)}[name]:
            raise ValueError(f"Unexpected {name} GCC scope: {scope}")
        return {"definitions": (symbols, definitions), "headers": (headers, links)}
