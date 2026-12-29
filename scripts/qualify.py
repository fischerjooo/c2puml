"""Repeatable Linux installed-wheel qualification against pinned C sources."""

import argparse
import hashlib
import json
import os
import platform
import resource
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median

from upstream_gcc import BOSCH_DEFINES, TASKS, kernel_defines, oracle

import c2puml

# Archive URL, SHA-256, input directory, file/diagram counts, median budget (ms).
SQLITE = (
    "https://www.sqlite.org/2024/sqlite-amalgamation-3460100.zip",
    "77823cb110929c2bcb0f5d48e4833b5c59a8a6e40cdea3936b99e199dbbe5784",
    "sqlite-amalgamation-3460100",
)
CASES = {
    "freertos": (
        "https://codeload.github.com/FreeRTOS/FreeRTOS-Kernel/tar.gz/refs/tags/V11.1.0",
        "0e21928b3bcc4f9bcaf7333fb1c8c0299d97e2ec9e13e3faa2c5a7ac8a3bc573",
        "FreeRTOS-Kernel-11.1.0",
        7,
        7,
        750,
    ),
    "bosch": (
        "https://codeload.github.com/boschsensortec/BME280_SensorAPI/tar.gz/refs/tags/bme280_v3.5.1",
        "485cefbcb23bcb7625170081a686cd73582194f4dc9b3464b8b3c5149283e977",
        "BME280_SensorAPI-bme280_v3.5.1",
        7,
        4,
        400,
    ),
    "lua": (
        "https://www.lua.org/ftp/lua-5.4.7.tar.gz",
        "9fbf5e28ef86c69858f6d3d34eccc32e911c1a28b4120ff3e84aaa70cfbf1e30",
        "lua-5.4.7/src",
        61,
        34,
        2000,
    ),
    "sqlite": (*SQLITE, 1, 1, 1500),
    "sqlite_impl": (*SQLITE, 1, 1, 8000),
    "zlib": (
        "https://codeload.github.com/madler/zlib/tar.gz/refs/tags/v1.3.1",
        "17e88863f3600672ab49182f217281b6fc4d3c762bde361935e436a95214d05c",
        "zlib-1.3.1",
        26,
        15,
        1500,
    ),
    "nanopb": (
        "https://codeload.github.com/nanopb/nanopb/tar.gz/refs/tags/0.4.9.1",
        "4575944a468718ef25f05eb01d994364650b581563089a9841986bb1e460eac3",
        "nanopb-0.4.9.1",
        7,
        3,
        750,
    ),
}
PROFILES = {
    "freertos": ("POSIX timers + mutexes", ""),
    "bosch": ("double", "defines: " + json.dumps(BOSCH_DEFINES)),
    "lua": ("overview", ""),
    "sqlite_impl": ("3.46.1 implementation · GCC -E -P", ""),
    "sqlite": ("3.46.1 public header", "render: {roots: ['*.h']}\ndefines: {}"),
    "nanopb": ("small", "defines: {}"),
    "zlib": (
        "default",
        """defines: {N: 5, W: 8, z_const: "", __STDC__: 1, __STDC_VERSION__: 201112, __x86_64__: 1, STDC: 1, Z_U4: unsigned, Z_U8: unsigned long, HAVE_MEMCPY: 1, HAVE_UNISTD_H: 1, ZEXPORT: "", ZEXTERN: extern, ZEXPORTVA: "", ZLIB_INTERNAL: "", local: static, FAR: ""}""",
    ),
}


def download(cache, name, offline):
    url, digest, *_ = CASES[name]
    path = cache / digest
    if not path.exists():
        if offline:
            raise FileNotFoundError(f"Missing {name} in offline cache: {path}")
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
            partial = Path(tmp.name)
        try:
            subprocess.run(
                [
                    "curl",
                    "--proto",
                    "=https",
                    "-fsSL",
                    "--retry",
                    "2",
                    "--max-time",
                    "45",
                    "-o",
                    partial,
                    url,
                ],
                check=True,
            )
            verify(partial, digest)
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)
    else:
        verify(path, digest)
    return path


def verify(path, digest):
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch. Remove {path} and retry.")


def sources(name, archive):
    # Copy only direct C inputs. Never extract paths or run upstream build scripts.
    folder = CASES[name][2]
    src = Path("src")
    src.mkdir()
    if name in ("sqlite", "sqlite_impl"):
        with zipfile.ZipFile(archive) as z:
            if name == "sqlite":
                (src / "sqlite3.h").write_bytes(z.read(folder + "/sqlite3.h"))
            else:
                Path("sqlite3.c").write_bytes(z.read(folder + "/sqlite3.c"))
                subprocess.run(
                    ["gcc", "-E", "-P", "sqlite3.c", "-o", src / "sqlite3.c"],
                    check=True,
                    timeout=60,
                )
    else:
        with tarfile.open(archive) as tar:
            if name == "bosch":
                for part in (
                    "common/common.h",
                    "humidity/humidity.c",
                    "pressure/pressure.c",
                    "temperature/temperature.c",
                ):
                    (src / Path(part).name).write_bytes(
                        tar.extractfile(f"{folder}/examples/{part}").read()
                    )
            if name == "freertos":
                Path("include").mkdir()
                port = f"{folder}/portable/ThirdParty/GCC/Posix/portmacro.h"
                Path("include/portmacro.h").write_bytes(tar.extractfile(port).read())
            for member in tar:
                path = Path(member.name)
                if (
                    name == "freertos"
                    and member.isfile()
                    and path.parent == Path(folder, "include")
                    and path.suffix == ".h"
                ):
                    Path("include", path.name).write_bytes(
                        tar.extractfile(member).read()
                    )
                if (
                    member.isfile()
                    and path.parent == Path(folder)
                    and path.suffix in {".h", ".c"}
                ):
                    (src / path.name).write_bytes(tar.extractfile(member).read())


def measure(name, archive, browser):
    _, digest, folder, count, diagrams, budget = CASES[name]
    profile, options = PROFILES[name]
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        sources(name, archive)
        if name == "freertos":
            options = "defines: " + json.dumps(kernel_defines())
        cfg = Path("view.yaml")
        cfg.write_text(f"source_folders: [src]\ninclude_depth: 8\n{options}\n")
        paths = sorted(Path("src").iterdir())
        loc = sum(len(p.read_bytes().splitlines()) for p in paths)
        times = []
        for i in range(6):
            start = time.perf_counter()
            result = c2puml.Project.load(cfg, jobs=1).run()
            elapsed = 1000 * (time.perf_counter() - start)
            if not i:
                expected = result.diagrams
            elif result.diagrams != expected:
                raise ValueError(f"{name}: nondeterministic output")
            else:
                times.append(elapsed)
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if (
            len(paths) != count
            or len(result.model.files) != count
            or len(expected) != diagrams
        ):
            raise ValueError(
                f"{name}: unexpected source or diagram count: {len(paths)}, {len(result.model.files)}, {len(expected)}"
            )
        metrics = {}
        for key, (ref, actual) in oracle(name, result).items():
            tp = len(ref & actual)
            metrics[key] = dict(
                expected=len(ref),
                detected=len(actual),
                missing=sorted(ref - actual),
                extra=sorted(actual - ref),
                precision=tp / max(len(actual), 1),
                recall=tp / len(ref),
                f1=2 * tp / (len(ref) + len(actual)),
            )
        args = [sys.executable, "-m", "c2puml"]
        for stage in ([], ["check", "--up-to-date", "--json"]):
            subprocess.run(
                [*args, *stage, "-c", cfg],
                check=True,
                stdout=subprocess.DEVNULL,
                timeout=60,
            )
        if any(
            Path("output", k).read_bytes() != v.encode() for k, v in expected.items()
        ):
            raise ValueError(f"{name}: CLI differs from API")
        if browser:
            files = {str(p): p.read_text() for p in [*paths, cfg]}
            (browser / name).write_text(
                json.dumps([dict(files=files, config=str(cfg), name=name), expected])
            )
        return dict(
            project=folder,
            profile=profile,
            sha256=digest,
            **(
                {"expanded_sha256": hashlib.sha256(paths[0].read_bytes()).hexdigest()}
                if name == "sqlite_impl"
                else {}
            ),
            files=count,
            loc=loc,
            diagrams=diagrams,
            metrics=metrics,
            median_ms=median(times),
            min_ms=min(times),
            max_ms=max(times),
            loc_s=round(loc * 1000 / median(times)),
            peak_kib=rss,
            budget_ms=budget,
            diagram_sha256=hashlib.sha256(
                json.dumps(expected, sort_keys=True).encode()
            ).hexdigest(),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/c2puml")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--browser", type=Path)
    parser.add_argument("--report", type=Path, default=Path("qualification.json"))
    args = parser.parse_args()
    cache = args.cache.resolve()
    cache.mkdir(exist_ok=True, parents=True)
    rows = []
    notices = []
    table = [
        "### Installed wheel · API load through diagrams, one warmup + five runs",
        "Project / profile | Files / LOC | GCC expected → detected (F1) | Diagrams | ms min / median / max | LOC/s | RSS MiB",
        "---|---|---|---|---|---|---",
    ]
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        for name in CASES:
            print(f"Checking {name}", flush=True)
            archive = download(cache, name, args.offline)
            if args.browser and name in ("lua", "nanopb", "bosch"):
                with tarfile.open(archive) as tar:
                    folder = CASES[name][2]
                    member = (
                        folder
                        + {
                            "lua": "/lua.h",
                            "nanopb": "/LICENSE.txt",
                            "bosch": "/LICENSE",
                        }[name]
                    )
                    notice = tar.extractfile(member).read().decode()
                    if name == "lua":
                        notice = notice[notice.rindex("Copyright (C) 1994-2024") :]
                    notices.append(notice)
            with ProcessPoolExecutor(1) as pool:
                row = pool.submit(
                    measure, name, archive, Path(tmp) if args.browser else None
                ).result()
            rows.append(row)
            scores = []
            for key, m in row["metrics"].items():
                scores.append(
                    f"{key} {m['expected']} → {m['detected']} ({m['f1']:.4f})"
                )
                allowed = (
                    {f"{file}:{task}" for file, task in TASKS.items()}
                    if (name, key) == ("freertos", "definitions")
                    else set()
                )
                if m["missing"] or m["extra"]:
                    for kind in ("missing", "extra"):
                        if m[kind]:
                            if len(m[kind]) > 5:
                                scores.append(f"{len(m[kind])} {kind} (see JSON)")
                            else:
                                scores.append(f"{kind} " + ", ".join(m[kind]))
                # lua_definitions verifies the exact annotation set independently.
                raw_lua = (name, key) == ("lua", "raw non-static")
                if (m["extra"] and not raw_lua) or set(m["missing"]) - allowed:
                    failures.append(f"{name} {key}: {m}")
            if row["median_ms"] > row["budget_ms"]:
                failures.append(f"{name}: median exceeded {row['budget_ms']} ms")
            table.append(
                "{project} / {profile} | {files} / {loc} | {scores} | {diagrams} | {min_ms:.1f} / {median_ms:.1f} / {max_ms:.1f} | {loc_s} | {rss:.1f}".format(
                    **row, scores=", ".join(scores), rss=row["peak_kib"] / 1024
                )
            )
        if args.browser:
            args.browser.write_text(
                "[" + ",".join((Path(tmp) / name).read_text() for name in CASES) + "]"
            )
    cpu = next(
        (
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        platform.machine(),
    )
    env = dict(
        commit=os.getenv("GITHUB_SHA", "local"),
        version=c2puml.__version__,
        python=platform.python_version(),
        gcc=subprocess.check_output(["gcc", "-dumpfullversion"], text=True).strip(),
        system=platform.platform(),
        cpu=cpu,
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(dict(**env, projects=rows), indent=2) + "\n")
    table.extend(
        [
            "",
            "Commit {commit} · c2puml {version} · Python {python} · GCC {gcc} · {cpu} · {system}".format(
                **env
            ),
            "",
            "Counts cover selected public declarations, return types, function definitions, selected type links and transitive headers. Lua raw non-static includes 19 helpers with storage hidden in a header macro. The expanded linkage check is separate from raw timing and Chromium. SQLite implementation timing excludes GCC preprocessing. FreeRTOS raw definitions include two known macro gaps. Expanded tasks check the compiler-to-CLI pipeline separately, outside timing and browser parity. See the methodology for scope. Peak RSS covers the native Python process.",
        ]
    )

    summary = "\n".join(table) + "\n"
    print(summary)
    if args.browser:
        args.browser.with_suffix(".md").write_text(summary)
        args.browser.with_suffix(".txt").write_text("\n".join(notices))
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(path, "a") as out:
            out.write(summary)
    if failures:
        raise SystemExit("\n".join(failures))


if __name__ == "__main__":
    main()
