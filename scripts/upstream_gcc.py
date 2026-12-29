"""Compiler checks for the pinned source trees, run from their parent."""

import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from c2puml import CParser


def _run(*args):
    return subprocess.check_output(args, text=True, timeout=60)


RTOS_FLAGS = ["-Iinclude", "-DconfigUSE_TIMERS=1", "-DconfigUSE_MUTEXES=1"]
TASKS = {"tasks.c": "prvIdleTask", "timers.c": "prvTimerTask"}
BOSCH_DEFINES = {"BME280_DOUBLE_ENABLE": 1, "BME280_INTF_RET_TYPE": "signed char"}


def kernel_defines():
    """Use the POSIX port defaults and the same scheduler settings as GCC."""
    Path("include/FreeRTOSConfig.h").write_text("""#define configUSE_PREEMPTION 1
#define configUSE_IDLE_HOOK 0
#define configUSE_TICK_HOOK 0
#define configTICK_RATE_HZ 1000
#define configMAX_PRIORITIES 8
#define configMINIMAL_STACK_SIZE 128
#define configTOTAL_HEAP_SIZE 65536
#define configUSE_16_BIT_TICKS 0
#define configUSE_CO_ROUTINES 0
#define configTIMER_TASK_PRIORITY 2
#define configTIMER_QUEUE_LENGTH 10
#define configTIMER_TASK_STACK_DEPTH 256
#define configUSE_TASK_NOTIFICATIONS 1
""")
    macros = _run(
        "gcc",
        *RTOS_FLAGS,
        "-dM",
        "-E",
        "-include",
        "FreeRTOS.h",
        "-x",
        "c",
        "/dev/null",
    )
    values = re.findall(
        r"^#define ((?:config|INCLUDE_|port)\w+) (\d+)[UL]*$", macros, re.M
    )
    return {
        **{k: int(v) for k, v in values},
        "PRIVILEGED_DATA": "",
        "PRIVILEGED_FUNCTION": "",
    }


def expanded_tasks(symbols):
    """Check the documented compiler-to-stdin workflow separately from raw input."""
    expected, detected = set(), set()
    for file, task in TASKS.items():
        key = f"{file}:{task}"
        source = _run("gcc", *RTOS_FLAGS, "-E", "-P", Path("src", file))
        if key not in symbols or not re.search(
            rf"static void {task}\(\s*void \*\s*pvParameters\s*\)\s*{{", source
        ):
            raise ValueError(f"Unexpected GCC task definition: {key}")
        expected.add(key)
        diagram = subprocess.check_output(
            [sys.executable, "-m", "c2puml", "--stdin", file],
            input=source,
            text=True,
            timeout=60,
        )
        if diagram.count(f"- static void {task}(void * pvParameters)") == 1:
            detected.add(key)
    return expected, detected


def sqlite_implementation(result, aux):
    # Check all non-self uses among these four records.
    fields = (
        ("sqlite3", "pVdbe", "Vdbe"),
        ("Vdbe", "db", "sqlite3"),
        ("Btree", "db", "sqlite3"),
        ("Btree", "pBt", "BtShared"),
        ("BtShared", "db", "sqlite3"),
        ("BtShared", "pWriter", "Btree"),
    )
    checks = "".join(
        f'_Static_assert(_Generic((({owner}*)0)->{field}, {target}*: 1, default: 0), "{owner}.{field}");\n'
        for owner, field, target in fields
    )
    subprocess.run(
        [
            "gcc",
            "-fsyntax-only",
            "-aux-info",
            aux,
            "-include",
            "src/sqlite3.c",
            "-x",
            "c",
            "-",
        ],
        input=checks,
        text=True,
        check=True,
        timeout=60,
    )
    # NF marks a definition. Skip the outer (*name...) of pointer returns.
    text = aux.read_text()
    pairs = re.findall(r":NF \*/ (static|extern) .*?\b(\w+) \((?!\*)", text)
    functions = [
        f for f in result.model.files["sqlite3.c"].functions if not f.is_declaration
    ]
    if (
        len(set(pairs)) != text.count(":NF */")
        or len(pairs) < 2528
        or sum(k == "extern" for k, _ in pairs) != 269
    ):
        raise ValueError(f"Unexpected expanded SQLite GCC scope: {len(pairs)}")
    if len(functions) != len({f.name for f in functions}):
        raise ValueError("Duplicate expanded SQLite function definitions")
    records = {owner.upper() for owner, _, _ in fields}
    edges = {
        f"{a} -> {b}"
        for a, b in re.findall(
            r"^TYPEDEF_(\w+) \.\.> TYPEDEF_(\w+) : <<uses>>$", result.single(), re.M
        )
        if a != b and a in records and b in records
    }
    return {
        "definitions": (
            {f"{k} {n}" for k, n in pairs},
            {f"{'static' if f.is_static else 'extern'} {f.name}" for f in functions},
        ),
        "selected links": (
            {f"{a.upper()} -> {b.upper()}" for a, _, b in fields},
            edges,
        ),
    }


def lua_definitions(files):
    """Compare raw and compiler-expanded implementations with GCC linkage."""
    expected, raw, expanded, annotated = set(), set(), set(), set()
    parser = CParser()
    # Identify the pinned profile's static annotation independently of the model.
    annotations = {
        name
        for header in Path("src").glob("*.h")
        for name in re.findall(
            r"^#define[ \t]+(\w+)[ \t]+static[ \t]+\w+[ \t]*$", header.read_text(), re.M
        )
    }
    with TemporaryDirectory() as tmp:
        aux = Path(tmp, "lua.txt")
        for src in sorted(Path("src").glob("*.c")):
            prefix = src.name + ":"
            _run("gcc", "-fsyntax-only", "-aux-info", aux, src)
            private = {}
            for linkage, ret, name in re.findall(
                r":NF \*/ (extern|static) (.*?)\b(\w+) \((?!\*)", aux.read_text()
            ):
                if linkage == "extern":
                    expected.add(prefix + name)
                else:
                    private[name] = ret.strip()
            # The pinned header supplies storage outside the raw C input.
            marked = {
                name: token
                for token, name in re.findall(
                    r"^(\w+)[ \t]+\w+[ \t]+\*?(\w+)[ \t]*\(", src.read_text(), re.M
                )
                if token in annotations
            }
            annotated.update(prefix + name for name in marked)
            for fn in files[src.name].functions:
                if fn.is_declaration:
                    continue
                if not fn.is_static:
                    raw.add(prefix + fn.name)
                if (
                    fn.name in marked
                    and fn.return_type != marked[fn.name] + " " + private[fn.name]
                ):
                    raise ValueError(
                        f"{prefix}{fn.name}: unexpected return {fn.return_type}"
                    )
            unit = parser.parse_source(_run("gcc", "-E", "-P", src), src.name)
            expanded.update(
                prefix + fn.name
                for fn in unit.functions
                if not fn.is_declaration and not fn.is_static
            )
    if len(expected) != 339 or len(annotated) != 19 or raw - expected != annotated:
        raise ValueError(
            f"Unexpected Lua linkage scope: {len(expected)}, {sorted(raw - expected)}"
        )
    return {
        "raw non-static": (expected, raw),
        "expanded external": (expected, expanded),
    }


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
        return {"public": (expected, set(actual)), **lua_definitions(files)}

    with TemporaryDirectory() as tmp:
        if name == "sqlite_impl":
            return sqlite_implementation(result, Path(tmp, "impl.txt"))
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

        flags = {
            "zlib": ["-DHAVE_UNISTD_H"],
            "nanopb": [],
            "freertos": RTOS_FLAGS,
            "bosch": [f"-D{k}={v}" for k, v in BOSCH_DEFINES.items()],
        }[name]
        symbols, definitions, headers, links = set(), set(), set(), set()
        for src in sorted(Path("src").glob("*.c")):
            obj = Path(tmp, "unit.o")
            _run("gcc", "-O0", *flags, "-c", src, "-o", obj)
            nm = _run("nm", "--defined-only", obj)
            prefix = src.name + ":"
            symbols.update(prefix + fn for fn in re.findall(r" [tT] (\w+)", nm))
            definitions.update(
                prefix + fn.name
                for fn in files[src.name].functions
                if not fn.is_declaration
            )
            if name == "freertos":
                continue  # This profile parses the kernel translation units only.
            deps = _run("gcc", *flags, "-MM", src)
            headers.update(
                prefix + Path(h).stem.upper() for h in deps.split() if h.endswith(".h")
            )
            diagram = result.diagrams[src.stem + ".puml"]
            links.update(
                prefix + h
                for h in re.findall(r" --> HEADER_(\w+) : <<include>>", diagram)
            )
        scope = len(symbols), len(headers)
        if (
            scope
            != {
                "zlib": (152, 60),
                "nanopb": (78, 8),
                "bosch": (39, 11),
                "freertos": (139, 0),
            }[name]
        ):
            raise ValueError(f"Unexpected {name} GCC scope: {scope}")
        checks = {"definitions": (symbols, definitions)}
        if name == "freertos":
            checks["expanded tasks"] = expanded_tasks(symbols)
        if headers:
            checks["headers"] = (headers, links)
        return checks
