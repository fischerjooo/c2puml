"""Compiler checks for the pinned source trees, run from their parent."""

import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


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
