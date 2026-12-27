"""Measure parse, transform, model encoding and diagram generation separately."""

from argparse import ArgumentParser
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from c2puml import Config, Generator, Parser, Transformer


def populate(folder, pairs, functions, shared):
    for i in range(pairs):
        header = "shared" if shared else f"unit{i}"
        if not shared or i == 0:
            (folder / f"{header}.h").write_text(
                "".join(f"int {header}_{j}(int n);\n" for j in range(functions))
            )
        (folder / f"unit{i}.c").write_text(
            f'#include "{header}.h"\n'
            + "".join(
                f"int unit{i}_{j}(int n) {{ return n + {j}; }}\n"
                for j in range(functions)
            )
        )


def measure(folder, count):
    config = Config(source_folders=[str(folder)])
    start = perf_counter()
    model = Parser().parse_model(config.source_folders, config=config)
    parsed = perf_counter()
    Transformer().transform_model(model, config)
    transformed = perf_counter()
    diagrams = Generator(config).render_project(model)
    rendered = perf_counter()
    model.to_bytes()
    encoded = perf_counter()
    if len(diagrams) != count:
        raise RuntimeError(f"Expected {count} diagrams, got {len(diagrams)}")
    return (
        parsed - start,
        transformed - parsed,
        rendered - transformed,
        encoded - rendered,
    )


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--files", type=int, default=100, help="Number of C source files"
    )
    parser.add_argument("--functions", type=int, default=25, help="Functions per file")
    parser.add_argument("--runs", type=int, default=7)
    parser.add_argument(
        "--shared", action="store_true", help="Include one common header"
    )
    args = parser.parse_args()
    if min(args.files, args.functions, args.runs) < 1:
        parser.error("counts must be positive")
    with TemporaryDirectory() as work:
        folder = Path(work)
        populate(folder, args.files, args.functions, args.shared)
        measure(folder, args.files)
        runs = [measure(folder, args.files) for _ in range(args.runs)]
    print(f"Median of {args.runs} runs after warm-up, {args.files} diagrams")
    for label, times in zip(("parse", "transform", "render", "encode"), zip(*runs)):
        print(f"{label:>10}  {median(times) * 1000:8.2f} ms")


if __name__ == "__main__":
    main()
