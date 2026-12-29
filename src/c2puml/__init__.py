"""Public Python interface for converting C declarations to PlantUML."""

import sys

from . import core
from .config import Config, ConfigError
from .core import (
    CParser,
    Generator,
    ModelVerifier,
    Parser,
    PreprocessorManager,
    Transformer,
)
from .core.parser import DuplicateFilenameError
from .core.preprocessor import ConditionalError
from .main import main
from .models import (
    Alias,
    Enum,
    EnumValue,
    Field,
    FileModel,
    Function,
    IncludeRelation,
    ProjectModel,
    Struct,
    Union,
)
from .project import Project, Result, convert

__version__ = "2026.4.0"
__author__ = "C2PUML Team"

# Preserve imports such as "from c2puml.parser import Parser".
for _module in ("parser", "generator", "transformer", "parser_tokenizer", "verifier"):
    globals()[_module] = sys.modules[f"{__name__}.{_module}"] = getattr(core, _module)

__all__ = [
    "main",
    "convert",
    "ConfigError",
    "ConditionalError",
    "DuplicateFilenameError",
    "Project",
    "Result",
    "Config",
    "Parser",
    "CParser",
    "Transformer",
    "Generator",
    "PreprocessorManager",
    "ModelVerifier",
    "ProjectModel",
    "FileModel",
    "Struct",
    "Enum",
    "EnumValue",
    "Union",
    "Field",
    "Function",
    "IncludeRelation",
    "Alias",
]
