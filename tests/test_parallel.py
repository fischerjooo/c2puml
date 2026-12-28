"""Automatic worker selection, stable output and serial recovery."""

import concurrent.futures
import multiprocessing
import os
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pytest

from c2puml import Config, CParser, Parser, Project


def _headers(folder: Path, count: int, size: int = 0, start: int = 0) -> None:
    padding = "/*" + "x" * size + "*/\n"
    for i in range(start, start + count):
        (folder / f"part{i:04}.h").write_text(
            padding + f"#if FEATURE\nvoid f{i}(void);\n#endif\n", encoding="utf-8"
        )


@pytest.fixture
def pools(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Record pool admissions even on a single-core CI runner."""
    from c2puml.core import workers

    monkeypatch.setattr(workers, "_cpu_count", lambda: 8)
    monkeypatch.setattr(workers, "_can_spawn", lambda: True)
    calls = []

    class LocalPool(concurrent.futures.ThreadPoolExecutor):
        def __init__(self, max_workers: int):
            calls.append(max_workers)
            super().__init__(max_workers=max_workers)

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", LocalPool)
    return calls


def test_auto_switches_after_tiny_files_and_preserves_every_result(
    tmp_path: Path, pools: list[int]
) -> None:
    _headers(tmp_path, 512)
    _headers(tmp_path, 265, 4096, start=512)
    args = dict(sources=tmp_path, roots="part0776.h", defines={"FEATURE": True})
    serial = Project.load(**args, jobs=1).run()
    assert not pools
    auto = Project.load(**args).run()
    assert pools == [4]
    assert len(auto.model.files) == 777
    assert auto.model.to_bytes() == serial.model.to_bytes()
    assert auto.diagrams == serial.diagrams
    assert "f776()" in auto.single()


def test_selection_counts_filtered_unique_paths_and_honors_limits(
    tmp_path: Path, pools: list[int]
) -> None:
    _headers(tmp_path, 64, 4096)
    path = str(tmp_path)
    filtered = Config(file_filters={"exclude": ["part0000"]})
    assert len(Parser().parse_model([path, path], config=filtered).files) == 63
    assert not pools
    assert len(CParser().parse_project(path).files) == 64
    assert pools == [4]
    Parser().parse_model([path], config=Config(jobs=2))
    assert pools == [4, 2]


def test_auto_avoids_pool_for_tiny_inputs_and_one_outlier(
    tmp_path: Path, pools: list[int]
) -> None:
    _headers(tmp_path, 550)
    _headers(tmp_path, 1, 1_000_000)
    assert len(CParser().parse_project(str(tmp_path)).files) == 550
    assert not pools


@pytest.mark.parametrize("failure", [PermissionError, BrokenProcessPool])
def test_unavailable_pool_resumes_from_first_unreturned_file(
    tmp_path: Path, pools: list[int], monkeypatch: pytest.MonkeyPatch, failure: type
) -> None:
    _headers(tmp_path, 522, 1024)

    class FailedPool(concurrent.futures.ProcessPoolExecutor):
        def map(self, fn, paths, **kwargs):
            if failure is PermissionError:
                raise failure("no permissions")
            for path in paths[:7]:
                yield fn(path)
            raise failure("lost process")

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FailedPool)
    parser = CParser()
    files = list(
        parser._parse_folders([tmp_path], True, Config(defines={"FEATURE": 1}))
    )
    assert pools == [4]
    assert [f.functions[0].name for f in files] == [f"f{i}" for i in range(522)]


def test_automatic_workers_do_not_hide_parse_errors(
    tmp_path: Path, pools: list[int], caplog: pytest.LogCaptureFixture
) -> None:
    _headers(tmp_path, 65, 4096)
    (tmp_path / "part0064.h").write_text("\n#error broken\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"part0064\.h: line 2: #error broken"):
        CParser().parse_project(str(tmp_path), config=Config(defines={}))
    assert pools == [4]
    assert "serial" not in caplog.text


def test_auto_respects_cpu_limits_and_nested_workers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from c2puml.core import workers

    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    assert workers._cpu_count() == 1
    monkeypatch.setattr(multiprocessing.current_process(), "name", "PoolWorker-1")
    assert not workers._can_spawn()


def test_discovery_errors_after_pool_start_are_not_swallowed(
    pools: list[int],
) -> None:
    from c2puml.core.workers import parse_files
    from c2puml.models import FileModel

    def sources():
        for i in range(140):
            yield str(i), str(i)
        raise PermissionError("directory became unreadable")

    with pytest.raises(PermissionError, match="directory became unreadable"):
        list(parse_files(lambda pair: FileModel(pair[0]), sources(), 2))


def test_automatic_workers_run_in_subprocesses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from c2puml.core import workers

    _headers(tmp_path, 64, 4096)
    monkeypatch.setattr(workers, "_cpu_count", lambda: 2)
    monkeypatch.setattr(workers, "_can_spawn", lambda: True)
    args = dict(sources=tmp_path, roots="part0001.h", defines={"FEATURE": True})
    serial = Project.load(**args, jobs=1).run()
    auto = Project.load(**args).run()
    assert auto.model.to_bytes() == serial.model.to_bytes()
    assert auto.diagrams == serial.diagrams


def test_custom_parser_can_keep_non_picklable_state(
    tmp_path: Path, pools: list[int]
) -> None:
    class CustomParser(CParser):
        pass

    _headers(tmp_path, 64, 4096)
    assert len(CustomParser().parse_project(str(tmp_path)).files) == 64
    assert pools == []


def test_parallel_include_warnings_reach_the_caller_in_order(
    tmp_path, monkeypatch, caplog
):
    from c2puml.core import workers

    monkeypatch.setattr(workers, "_cpu_count", lambda: 2)
    for name in ("z.c", "a.c"):
        (tmp_path / name).write_text(
            "#include UNKNOWN\n#if 0\n#include NO\n#endif\n#include NEXT\n"
        )
    results = []
    for jobs in (1, 2):
        caplog.clear()
        results.append(
            Project.load(sources=tmp_path, defines={}, jobs=jobs).run().diagrams
        )
        assert [
            record.c2puml_location
            for record in caplog.records
            if hasattr(record, "c2puml_location")
        ] == [
            (str(tmp_path / name), line) for name in ("a.c", "z.c") for line in (1, 5)
        ]
    assert results[0] == results[1]


def test_pool_retry_discards_unreturned_warnings(tmp_path, pools, monkeypatch, caplog):
    class FailedPool(concurrent.futures.ProcessPoolExecutor):
        def map(self, fn, paths, **kwargs):
            yield fn(paths[0])
            fn(paths[1])
            raise BrokenProcessPool("lost process")

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FailedPool)
    for name in ("a.c", "b.c"):
        (tmp_path / name).write_text("#include UNKNOWN\n" * 55)
    Project.load(sources=tmp_path, defines={}, jobs=2).run()
    assert pools == [2]
    assert caplog.text.count("Skipped '") == 100
    assert caplog.text.count("suppressed") == 2
    caplog.clear()
    CParser().parse_source("#include NEXT", defines={})
    assert "main.c:1: Skipped" in caplog.text
