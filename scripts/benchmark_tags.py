"""Time type resolution alone on a chain of headers sharing a C tag."""

from argparse import ArgumentParser
from statistics import median
from timeit import repeat

from c2puml import Field, FileModel, ProjectModel, Struct


def build_chain(count: int) -> ProjectModel:
    files = {}
    for name in ("One", "Other"):
        record = Struct(name, tag_name="State")
        header = FileModel(f"{name}.h", structs={name: record})
        files[header.name] = header
    previous = "One.h"
    for i in range(count):
        record = Struct(f"Entry{i}", fields=[Field("state", "struct State *")])
        header = FileModel(
            f"node{i}.h", includes={previous}, structs={record.name: record}
        )
        files[header.name] = header
        previous = header.name
    return ProjectModel("chain", ".", files)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--headers", type=int, default=2000)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if min(args.runs, args.headers) < 1:
        parser.error("counts must be positive")
    model = build_chain(args.headers)
    times = repeat(model.update_uses_fields, number=1, repeat=args.runs)
    for i in range(args.headers):
        if model.files[f"node{i}.h"].structs[f"Entry{i}"].uses != ["One"]:
            raise RuntimeError(f"Incorrect tag resolution in node{i}.h")
    print(
        f"Type resolution for {args.headers} consumers and 2 definitions "
        f"(median of {args.runs} runs): {median(times) * 1000:.2f} ms"
    )


if __name__ == "__main__":
    main()
