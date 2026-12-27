"""Command-line entry point for the C to PlantUML workflow."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import Config, load_config_from_path
from .core.generator import Generator, validate_destinations
from .core.rendering import RenderOptions
from .core.parser import Parser
from .core.transformer import Transformer
from .models import ProjectModel

COMMANDS = ("init", "check", "parse", "transform", "generate")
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
CONFIG_FILES = ("c2puml.yaml", "c2puml.yml", "c2puml.json", "config.json")


def _arguments(argv):
    parser = argparse.ArgumentParser(
        prog="c2puml",
        description="Generate PlantUML diagrams from C code. The default runs all stages.",
        epilog="""Examples:
  c2puml -s src -o diagrams
  c2puml init                  create an editable c2puml.yaml
  c2puml check --profile api   parse, transform and render without writing
  c2puml -c project.yaml --stdout
  c2puml -c config.json generate --template team.puml.j2
""",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "steps",
        nargs="*",
        metavar="[CONFIG] [COMMAND]",
        help="Optional config path and one of " + ", ".join(COMMANDS),
    )
    parser.add_argument(
        "-c", "--config", help="JSON/YAML file or directory of ordered fragments"
    )
    parser.add_argument(
        "-s",
        "--source",
        action="append",
        help="Source directory, repeat for more. Overrides source_folders",
    )
    parser.add_argument(
        "-o", "--output", "--output-dir", help="Override output directory"
    )
    parser.add_argument("--profile", help="Apply a named configuration profile")
    parser.add_argument(
        "--template", help="Use a Jinja template, or create one with init"
    )
    parser.add_argument(
        "--print-config",
        action="store_true",
        help="Print effective settings as JSON and exit",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Emit one diagram to stdout without writing files",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show detailed processing logs"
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
    if args.stdout and (args.command not in (None, "generate") or args.print_config):
        parser.error("--stdout requires a full run or generate")
    return args


def _init(args):
    import yaml

    path = Path(args.config or "c2puml.yaml")
    if path.suffix.lower() not in (".yaml", ".yml", ".json"):
        raise ValueError("Choose a .yaml, .yml or .json file for init")
    if args.profile or args.print_config:
        raise ValueError("init accepts --config, --source, --output and --template")
    base = path.parent if path.suffix.lower() != ".json" else Path.cwd()

    def relative(filename, folder):
        try:
            return Path(os.path.relpath(filename, folder)).as_posix()
        except ValueError:  # Paths on separate Windows drives.
            return Path(filename).resolve().as_posix()

    output = relative(args.output or "output", base)
    settings = {
        "project_name": Path.cwd().name or "project",
        "source_folders": [relative(p, base) for p in (args.source or ["."])],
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
    path.parent.mkdir(parents=True, exist_ok=True)
    if args.template:
        template = Path(args.template)
        if path.exists() or template.resolve() == path.resolve():
            raise ValueError(f"Choose a new configuration path instead of {path}")
        settings["render"]["template"] = relative(template, path.parent)
        template.parent.mkdir(parents=True, exist_ok=True)
        with template.open("x", encoding="utf-8") as file:
            file.write(STARTER)
    text = (
        json.dumps(settings, indent=2) + "\n"
        if path.suffix.lower() == ".json"
        else yaml.safe_dump(settings, sort_keys=False, allow_unicode=True)
    )
    with path.open("x", encoding="utf-8") as file:
        file.write(text)
    print(f"Created {path}. Edit source_folders, then run c2puml check -c {path}")
    return 0


def _settings(args):
    path = (
        Path(args.config)
        if args.config
        else next((Path(name) for name in CONFIG_FILES if Path(name).is_file()), None)
    )
    inputs = set()
    directory = Path.cwd()
    if path is None:
        if args.profile:
            raise ValueError("--profile needs a configuration file")
        if not args.source and args.command not in ("generate", "transform"):
            raise ValueError(
                "No config found. Use c2puml init, -c FILE, or -s SOURCE_DIR."
            )
        data = {"project_name": Path.cwd().name or "project"}
    else:
        data = load_config_from_path(path, args.profile, inputs=inputs)
        directory = (path if path.is_dir() else path.parent).resolve()
    # Existing JSON projects and fragment folders use working-directory-relative paths.
    base = (
        directory if path and path.suffix.lower() in (".yaml", ".yml") else Path.cwd()
    )
    if args.source:
        data["source_folders"] = [str(Path(p).resolve()) for p in args.source]
    if args.output:
        data["output_dir"] = str(Path(args.output).resolve())
    try:
        config = Config(data)
        config.validate(require_sources=args.command not in ("generate", "transform"))
    except ValueError as exc:
        if path:
            raise ValueError(f"{path}: {exc}") from exc
        raise
    config.source_folders = list(
        dict.fromkeys(str((base / p).resolve()) for p in config.source_folders)
    )
    config.output_dir = str((base / config.output_dir).resolve())
    if args.template:
        config.render.pop("inline", None)
        config.render["template"] = str(Path(args.template).resolve())
    elif config.render.get("template") and isinstance(config.render["template"], str):
        config.render["template"] = str(
            (directory / config.render["template"]).resolve()
        )
    return config, inputs


def _model_names(config):
    names = (config.model_output_path, config.model_transformed_output_path)
    for name in names:
        if (
            Path(name).name != name
            or "/" in name
            or "\\" in name
            or ":" in name
            or not name.lower().endswith(".json")
        ):
            raise ValueError(
                f"Expected a .json filename inside output_dir, got {name!r}"
            )
    if names[0].casefold() == names[1].casefold():
        raise ValueError("Raw and transformed models must have different filenames")
    return names


def _run(args, config, inputs):
    raw, transformed = _model_names(config)
    if args.print_config:
        print(
            json.dumps(
                {**config.to_dict(), "render": vars(RenderOptions.load(config.render))},
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    command = args.command
    if command == "check":
        missing = [p for p in config.source_folders if not Path(p).is_dir()]
        if missing:
            raise ValueError(f"Source folder not found: {', '.join(missing)}")
    output = Path(config.output_dir)
    if config.render.get("template") and isinstance(config.render["template"], str):
        inputs.add(Path(config.render["template"]).resolve())
    generator = Generator(config) if command in (None, "check", "generate") else None
    preview = command == "check" or args.stdout
    if not preview:
        output.mkdir(parents=True, exist_ok=True)

    # Stage all outputs next to their destinations. No file is replaced until every
    # input, transformation and template has succeeded. Previews never touch disk.
    staging = nullcontext(None) if preview else TemporaryDirectory(dir=output)
    with staging as tmp:
        stage = Path(tmp) if tmp else None
        if command in (None, "check", "parse"):
            model = Parser().parse_model(
                config.source_folders, config.recursive_search, config
            )
            if stage:
                model.save(stage / raw)
        elif command == "generate":
            # Never render an obsolete transformation after a later parse-only run.
            candidates = [
                p for p in (output / transformed, output / raw) if p.is_file()
            ]
            if not candidates:
                raise ValueError(f"No model in {output}. Run parse first.")
            model = ProjectModel.load(
                max(candidates, key=lambda p: p.stat().st_mtime_ns)
            )
        else:
            model = ProjectModel.load(output / raw)

        if command in (None, "check", "transform"):
            model = Transformer().transform_model(model, config)
            if stage:
                model.save(stage / transformed)

        if generator is not None:
            diagrams = generator.render_project(model)
            if not diagrams:
                raise ValueError(
                    "No diagrams. Check source_folders, file_filters and render.roots."
                )
            inputs.update(generator.templates.inputs)
            if args.stdout:
                if len(diagrams) != 1:
                    raise ValueError(
                        f"--stdout needs one diagram, got {len(diagrams)}. Set render.roots or render.scope: project."
                    )
                sys.stdout.write(next(iter(diagrams.values())))
                return 0
            if command == "check":
                validate_destinations(output, [raw, transformed, *diagrams], inputs)
                print(
                    f"Checked {len(model.files)} files. Would write {len(diagrams)} diagram(s) to {output}"
                )
                for name in diagrams:
                    print(f"  {name}")
                return 0
            for name, content in diagrams.items():
                (stage / name).write_bytes(content.encode("utf-8"))

        paths = sorted(stage.iterdir())
        validate_destinations(output, [path.name for path in paths], inputs)
        for path in paths:
            os.replace(path, output / path.name)

    if command == "parse":
        print(f"Model saved to {output / raw}")
    elif command == "transform":
        print(f"Transformed model saved to {output / transformed}")
    else:
        print(
            f"PlantUML generation complete. Wrote {len(diagrams)} diagram(s) to {output}"
        )
    return 0


def main(argv=None) -> int:
    args = _arguments(argv)
    stream = sys.stderr if args.stdout or args.print_config else sys.stdout
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
        stream=stream,
    )
    try:
        if args.command == "init":
            return _init(args)
        return _run(args, *_settings(args))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"c2puml: {exc}", file=stream)
        return 1


if __name__ == "__main__":
    sys.exit(main())
