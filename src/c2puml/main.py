"""Translate command-line arguments into a Project invocation."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from .config import Config, Jobs, read_config
from .core.parser import source_directory
from .core.rendering import RenderOptions
from .outputs import output_directory, validate_destinations
from .project import STAGES, Project, Result, convert
from .utils import decode_source

COMMANDS = ("init", "check", *STAGES)
CONFIG_FILES = ("c2puml.yaml", "c2puml.yml", "c2puml.json", "config.json")
STARTER = """@startuml {{ diagram_name }}
title {{ project_name | puml_quote }} / {{ stem | puml_quote }}
hide circle

{% for node in nodes %}
{{ node.puml }}

{% endfor %}
{% for edge in edges %}
{{ edge.puml }}
{% endfor %}
@enduml
"""


def parse_jobs(value: str) -> Jobs:
    """Convert command-line worker counts without coercing YAML values."""
    if value == "auto":
        return "auto"
    try:
        return int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "expected 'auto' or a positive integer"
        ) from None


def _nonempty(value: str) -> str:
    """Reject an empty shell variable before discovery or init applies defaults."""
    if not value.strip():
        raise argparse.ArgumentTypeError("expected a non-empty value")
    return value


def _arguments(argv):
    from . import __version__

    parser = argparse.ArgumentParser(
        prog="c2puml",
        description="Generate PlantUML from C. Omit the command to run all stages.",
        epilog="Start with 'c2puml -s src' or 'c2puml init -s src --template layout.j2'.",
        allow_abbrev=False,
    )
    add = parser.add_argument
    add("--version", action="version", version=f"c2puml {__version__}")
    add("steps", type=_nonempty, nargs="*", metavar="COMMAND", help=", ".join(COMMANDS))
    add(
        "-c",
        "--config",
        type=_nonempty,
        help="JSON/YAML file or directory of ordered fragments",
    )
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument(
        "-s",
        "--source",
        type=_nonempty,
        action="append",
        help="Source directory, repeat for more. All supplied directories must exist. "
        "transform and generate use saved models and do not reread C files.",
    )
    inputs.add_argument(
        "--stdin",
        type=_nonempty,
        metavar="NAME",
        help="Read one C file from stdin and print its diagram, e.g. --stdin api.h",
    )
    add(
        "--root",
        type=_nonempty,
        action="append",
        metavar="FILE_OR_GLOB",
        help="Choose diagram roots, e.g. --root api.h or --root '*.h' (repeatable)",
    )
    add(
        "-o",
        "--output",
        "--output-dir",
        type=_nonempty,
        help="Override output directory",
    )
    add(
        "-j",
        "--jobs",
        type=parse_jobs,
        metavar="N|auto",
        help="Choose parser workers automatically (default) or set a limit (1 for serial)",
    )
    add("--profile", type=_nonempty, help="Apply a named configuration profile")
    add(
        "-D",
        "--define",
        action="append",
        metavar="NAME[=VALUE]",
        help="Set a C macro when parsing source (repeatable)",
    )
    add(
        "--var",
        action="append",
        metavar="NAME=TEXT",
        help="Set a template variable (repeatable)",
    )
    add(
        "--template", type=_nonempty, help="Use a Jinja layout, or create one with init"
    )
    add(
        "--transform",
        "--transformations",
        dest="transformations",
        metavar="FILE",
        type=_nonempty,
        help="Apply additional YAML or JSON rules during transformation",
    )
    add("-v", "--verbose", action="store_true", help="Show detailed logs")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--list-profiles", action="store_true", help="List available profiles"
    )
    mode.add_argument(
        "--print-config", action="store_true", help="Print effective settings as JSON"
    )
    mode.add_argument(
        "--stdout", action="store_true", help="Print one diagram without writing files"
    )
    mode.add_argument(
        "--diagrams-only", action="store_true", help="Skip writing JSON models"
    )
    add(
        "--up-to-date",
        action="store_true",
        help="With check, fail if an expected .puml file is missing or changed",
    )
    add(
        "--json",
        action="store_true",
        help="With check, print one machine-readable JSON report",
    )
    args = parser.parse_intermixed_args(argv)
    args.command = None
    for part in args.steps:
        if part in COMMANDS and not args.command:
            args.command = part
        elif not args.config and part not in COMMANDS:
            args.config = part
        else:
            parser.error(f"unexpected argument: {part}")
    if (args.json or args.up_to_date) and (
        args.command != "check" or args.print_config or args.list_profiles
    ):
        parser.error("--json and --up-to-date require check without other report modes")
    if not (args.print_config or args.list_profiles):
        if args.command in ("transform", "generate") and (
            args.define or args.jobs is not None
        ):
            option = "-D/--define" if args.define else "-j/--jobs"
            parser.error(
                f"{args.command} reads a saved model. Use {option} with parse "
                "or a full build."
            )
        if args.transformations and args.command in ("parse", "generate"):
            parser.error(
                f"{args.command} does not apply rules. Use --transform/--transformations "
                "with the transform command or a full build."
            )
        if args.command in ("parse", "transform") and (args.template or args.var):
            option = "--template" if args.template else "--var"
            parser.error(
                f"{args.command} does not render diagrams. Use {option} with "
                "generate or a full build."
            )
    if args.root and (args.stdin is not None or args.command == "parse"):
        parser.error(
            "--root selects diagram files and cannot be used with --stdin or parse"
        )
    if args.stdin is not None:
        if args.jobs is not None:
            parser.error(
                "--stdin reads one file. Use -j/--jobs with a source directory."
            )
        if (
            args.command
            or args.diagrams_only
            or args.print_config
            or args.list_profiles
            or args.output
        ):
            parser.error("--stdin reads one source and writes a diagram to stdout")
        args.stdout = True
    if args.stdout and args.command not in (None, "generate"):
        parser.error("--stdout requires a full run or generate")
    if args.diagrams_only and args.command not in (None, "check"):
        parser.error("--diagrams-only requires a full run or check")
    return args


def _relative(filename, folder):
    try:
        return Path(os.path.relpath(filename, folder)).as_posix()
    except ValueError:  # Paths on separate Windows drives.
        return Path(filename).resolve().as_posix()


def _init(args):
    import yaml

    if (
        args.profile
        or args.print_config
        or args.list_profiles
        or args.var
        or args.define
        or args.transformations
    ):
        raise ValueError(
            "init accepts --config, --source, --root, --jobs, --output and --template"
        )
    path = Path(args.config or "c2puml.yaml")
    if path.suffix.lower() not in (".yaml", ".yml", ".json"):
        raise ValueError("Choose a .yaml, .yml or .json file for init")
    for folder in args.source or ():
        try:
            source_directory(folder)
        except ValueError as exc:
            raise ValueError(
                f"{exc}. Use -s for an existing directory and --root for a file "
                "(for example, c2puml init -s . --root api.h)."
            ) from exc
    base = Path.cwd() if path.suffix.lower() == ".json" else path.parent
    output = _relative(args.output or "output", base)
    settings = {
        "project_name": Path.cwd().name or "project",
        "source_folders": [_relative(p, base) for p in (args.source or ["."])],
        "output_dir": output,
        "include_depth": 1,
        "render": {"sections": ["macros", "globals", "functions"]},
        "profiles": {
            "api": {
                "output_dir": (Path(output) / "api").as_posix(),
                "render": {
                    "visibility": "public",
                    "sections": ["functions"],
                    "labels": {"functions": "Public API"},
                },
            }
        },
    }
    if args.root or args.jobs is not None:
        project = Project.load(
            sources=args.source or ["."], roots=args.root, jobs=args.jobs
        )
        if args.jobs is not None:
            settings["jobs"] = project.config.jobs
        if args.root:
            settings["render"]["roots"] = project.config.render["roots"]
    template = Path(args.template) if args.template else None
    if template:
        settings["render"]["template"] = _relative(template, path.parent)
    # Preflight the starter files together before creating either parent.
    starters = [path, template] if template else [path]
    planned = {item.resolve() for item in starters}
    if len(planned) != len(starters):
        raise ValueError("Configuration and template must use different paths")
    models = (Config.model_output_path, Config.model_transformed_output_path)
    for view in (settings, *settings["profiles"].values()):
        destination = base / view["output_dir"]
        validate_destinations(destination, models, planned)
        planned.update((destination / name).resolve() for name in models)
    for item in starters:
        if os.path.lexists(item):
            raise FileExistsError(f"File already exists: {item}")
        output_directory(item.parent, planned)
    text = (
        json.dumps(settings, indent=2) + "\n"
        if path.suffix.lower() == ".json"
        else yaml.safe_dump(settings, sort_keys=False, allow_unicode=True)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        try:
            if template:
                template.parent.mkdir(parents=True, exist_ok=True)
                with template.open("x", encoding="utf-8") as layout:
                    layout.write(STARTER)
            file.write(text)
        except OSError:
            file.close()
            path.unlink()
            raise
    print(f"Created {path}. Run c2puml check -c {path}")


def _assignments(items, *, macro=False):
    result = {}
    for item in items or ():
        key, sep, value = item.partition("=")
        if not key.strip() or (not macro and not sep):
            raise ValueError(f"Expected NAME=VALUE, got {item!r}")
        result[key] = value if sep else 1
    return result


def _report_check(result: Result, output: str, *, compare: bool, as_json: bool) -> int:
    """Emit the same check result for humans and for build tools."""
    outdated = result.outdated_diagrams(output) if compare else None
    count = len(result.model.files)
    names = sorted(result.diagrams)
    if as_json:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "ok": not outdated,
                    "files": count,
                    "diagrams": names,
                    "outdated": outdated,
                },
                sort_keys=True,
            )
        )
    elif outdated is not None:
        if outdated:
            for name in sorted(outdated):
                print(f"{outdated[name]}: {name}")
        else:
            print(f"All {len(names)} diagram(s) are up to date.")
    else:
        print(f"Checked {count} files. Would write {len(names)} diagram(s) to {output}")
        for name in names:
            print(f"  {name}")
    return int(bool(outdated))


def _write_diagram(text: str) -> None:
    """Keep redirected PlantUML byte-identical to the UTF-8 file writer."""
    stream = sys.stdout
    buffer = getattr(stream, "buffer", None)
    if buffer is None or stream.isatty():
        stream.write(text)
    else:
        stream.flush()
        buffer.write(text.encode("utf-8"))


def _run(args):
    if args.command == "init":
        return _init(args)
    path = args.config or next((p for p in CONFIG_FILES if Path(p).is_file()), None)
    if args.list_profiles:
        for name in sorted(read_config(path).get("profiles", {}) if path else ()):
            print(name)
        return
    if (
        not path
        and not args.source
        and args.stdin is None
        and args.command not in ("generate", "transform")
    ):
        if not args.root:
            raise ValueError(
                "No config found. Use c2puml init, -c FILE, or -s SOURCE_DIR."
            )
        args.source = []
        for name in args.root:
            if not Path(name).is_file():
                raise ValueError(
                    f"No root file {name!r}. Use -s SOURCE_DIR for patterns."
                )
            args.source.append(Path(name).parent)
    project = Project.load(
        path,
        profile=args.profile,
        sources=args.source,
        roots=args.root,
        jobs=args.jobs,
        output=args.output,
        template=args.template,
        transformations=args.transformations,
        defines=_assignments(args.define, macro=True) if args.define else None,
        variables=_assignments(args.var),
    )
    config = project.config
    if args.stdin is not None:
        buffer = getattr(sys.stdin, "buffer", None)
        source = sys.stdin.read() if buffer is None else decode_source(buffer.read())
        _write_diagram(convert(source, filename=args.stdin, config=config))
        return
    if args.print_config:
        settings = config.to_dict()
        settings["render"] = vars(RenderOptions.load(config.render))
        print(json.dumps(settings, indent=2, ensure_ascii=False))
        return
    if args.command in ("transform", "generate") and args.source:
        for folder in config.source_folders:
            try:
                source_directory(folder)
            except ValueError as exc:
                raise ValueError(
                    f"{exc}. Omit --source to use the saved model offline."
                ) from exc
    result = project.run(
        args.command or "build",
        write=not args.stdout and args.command != "check",
        diagrams_only=args.diagrams_only,
        check_writable=not args.up_to_date,
    )
    diagrams = result.diagrams
    if args.stdout:
        _write_diagram(result.single())
    elif args.command == "check":
        return _report_check(
            result, config.output_dir, compare=args.up_to_date, as_json=args.json
        )
    elif args.command == "parse":
        print(f"Model saved to {Path(config.output_dir) / config.model_output_path}")
    elif args.command == "transform":
        print(
            f"Transformed model saved to {Path(config.output_dir) / config.model_transformed_output_path}"
        )
    else:
        print(
            f"PlantUML generation complete. Wrote {len(diagrams)} diagram(s) to {config.output_dir}"
        )


def main(argv: list[str] | None = None) -> int:
    """Run the CLI without redirecting the host application's root logger."""
    args = _arguments(argv)
    machine_output = args.stdout or args.print_config or args.list_profiles or args.json
    stream = sys.stderr if machine_output else sys.stdout
    logger = logging.getLogger(__package__)
    previous = logger.level, logger.propagate
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG if args.verbose else logging.WARNING)
    logger.propagate = False
    try:
        return _run(args) or 0
    except (OSError, ValueError, RuntimeError) as exc:
        if args.json:
            print(json.dumps({"schema_version": 1, "ok": False, "error": str(exc)}))
        else:
            print(f"c2puml: {exc}", file=stream)
        return 1
    finally:
        logger.removeHandler(handler)
        handler.close()
        logger.setLevel(previous[0])
        logger.propagate = previous[1]
