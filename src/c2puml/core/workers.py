"""Schedule independent translation units in deterministic discovery order."""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from itertools import chain, islice
from typing import TypeVar

from ..config import Jobs

Source = tuple[str, str]
_Result = TypeVar("_Result")
_logger = logging.getLogger(__name__)

# Bound both the cost of the estimate and the number of automatic workers.
_AUTO_WORKERS = 4
_WINDOW = 512
_MIN_FILES = 64
_SAMPLE = 32
_MIN_BYTES = 192 * 1024


def _cpu_count() -> int:
    """Respect CPU affinity on Python versions without process_cpu_count."""
    count = os.cpu_count() or 1
    if hasattr(os, "process_cpu_count"):
        return min(count, os.process_cpu_count() or 1)
    if hasattr(os, "sched_getaffinity"):
        try:
            return min(count, len(os.sched_getaffinity(0)))
        except OSError:
            pass
    return count


def _can_spawn() -> bool:
    """Avoid nested pools and re-importing an interactive session."""
    import multiprocessing
    import threading

    process = multiprocessing.current_process()
    main = sys.modules.get("__main__")
    # Installed console launchers may run __main__ from inside a zip file.
    script = getattr(main, "__file__", None)
    spec = getattr(main, "__spec__", None)
    return (
        process.name == "MainProcess"
        and not process.daemon
        and not getattr(sys, "frozen", False)
        and bool(spec or (script and os.path.isfile(script)))
        and threading.active_count() == 1
    )


def _enough_work(paths: list[Source]) -> bool:
    """Estimate input volume using a bounded sample after filtering.

    Limit the contribution of any one file. A single huge translation unit
    cannot be split among workers. Recheck later windows of mixed projects.
    """
    if len(paths) < _MIN_FILES:
        return False
    total = 0
    for i in range(_SAMPLE):
        path, _ = paths[i * (len(paths) - 1) // (_SAMPLE - 1)]
        try:
            total += min(os.path.getsize(path), 8192)
        except OSError:
            # Let the regular file read report failures in discovery order.
            continue
    return total * len(paths) >= _SAMPLE * _MIN_BYTES


def parse_files(
    parse: Callable[[Source], _Result], paths: Iterator[Source], jobs: Jobs
) -> Iterator[_Result]:
    """Admit a process pool only when the input justifies its startup cost."""
    if jobs == "auto":
        while window := list(islice(paths, _WINDOW)):
            if _enough_work(window):
                paths = chain(window, paths)
                jobs = _AUTO_WORKERS if _can_spawn() else 1
                break
            yield from map(parse, window)
        else:
            return
    elif jobs > 1:
        # A caller such as multiprocessing.Pool may already own the workers.
        # Daemonic workers cannot start children, even with an explicit limit.
        from multiprocessing import current_process

        if current_process().daemon:
            jobs = 1

    workers = min(jobs, _cpu_count()) if jobs > 1 else 1
    if workers < 2:
        yield from map(parse, paths)
        return
    if os.name == "nt":
        workers = min(workers, 61)  # ProcessPoolExecutor's Windows limit.
    batch_size = workers * 64
    batch = list(islice(paths, batch_size))
    workers = min(workers, len(batch))
    if workers < 2:
        yield from map(parse, batch)
        return

    from concurrent.futures import ProcessPoolExecutor
    from concurrent.futures.process import BrokenProcessPool

    _logger.debug("Parsing sources with %d workers", workers)
    # Older Python versions eagerly queue every item passed to pool.map.
    # Limit outstanding paths and keep completed results in discovery order.
    with ExitStack() as stack:
        pool = None
        while batch:
            returned = 0
            try:
                if pool is None:
                    pool = stack.enter_context(ProcessPoolExecutor(max_workers=workers))
                chunk = max(1, len(batch) // (workers * 4))
                for model in pool.map(parse, batch, chunksize=chunk):
                    returned += 1
                    yield model
            except (OSError, BrokenProcessPool, NotImplementedError) as exc:
                _logger.warning(
                    "Worker pool unavailable, resuming serial parsing: %s", exc
                )
                batch = batch[returned:]
                break
            # Discovery failures must propagate, even after a successful batch.
            batch = list(islice(paths, batch_size))
        else:
            return

    yield from map(parse, chain(batch, paths))
