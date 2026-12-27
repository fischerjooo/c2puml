"""Compare c2puml's object and function return types with GCC's C17 type system."""

import subprocess
from collections.abc import Iterator
from itertools import product

from c2puml import CParser


def chains() -> Iterator[str]:
    """Encode pointer, array and function operators in each identifier, inside out."""
    for depth in range(1, 9):
        for operators in product("paf", repeat=depth):
            chain = "".join(operators)
            # Functions cannot return arrays or functions. Arrays cannot hold functions.
            if not any(pair in chain for pair in ("fa", "ff", "af")):
                yield chain


def declaration(name: str, grouping: str) -> str:
    text = f"(({name}))" if grouping == "name" else name
    for index, operator in enumerate(name):
        if operator == "p":
            text = "*" + text
        else:
            if index and name[index - 1] == "p":
                text = f"({text})"
            text += f"[{2 + index % 3}]" if operator == "a" else f"(int arg{index})"
    if grouping == "whole":
        text = f"(({text}))"
    return f"int {text};"


def check(grouping: str) -> int:
    cases = {name: declaration(name, grouping) for name in chains()}
    source = "\n".join(cases.values())
    model = CParser().parse_source(source, "declarators.h")
    objects = {g.name: g.type for g in model.globals}
    functions = {f.name: f for f in model.functions}
    count = len(model.globals) + len(model.functions)
    if count != len(cases):
        raise ValueError(
            f"{grouping}: expected {len(cases)} declarations, found {count}"
        )

    checks = []
    for name, original in cases.items():
        if name.startswith("f"):
            fn = functions.get(name)
            if (
                not fn
                or not fn.is_declaration
                or [(p.name, p.type) for p in fn.parameters] != [("arg0", "int")]
            ):
                raise ValueError(f"Incorrect function signature for {original}")
            expression, expected = f"{name}(0)", fn.return_type
        else:
            if name not in objects:
                raise ValueError(f"Missing object for {original}")
            expression, expected = name, objects[name]
        checks.append(
            f"_Static_assert(__builtin_types_compatible_p(__typeof__({expression}), "
            f'{expected}), "{original}");'
        )
    subprocess.run(
        [
            "gcc",
            "-std=c17",
            "-pedantic-errors",
            "-fsyntax-only",
            "-fmax-errors=5",
            "-x",
            "c",
            "-",
        ],
        input=source + "\n" + "\n".join(checks) + "\n",
        text=True,
        check=True,
    )
    return len(checks)


if __name__ == "__main__":
    total = sum(check(grouping) for grouping in ("minimal", "name", "whole"))
    print(f"GCC verified {total} C17 declarators.")
