#!/usr/bin/env python3
"""
Parser module for C to PlantUML converter - Step 1: Parse C code files and generate model.json
"""
import logging
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List

from ..models import (
    Enum,
    EnumValue,
    Field,
    FileModel,
    Function,
    ProjectModel,
    Struct,
    Union,
)
from ..utils import detect_file_encoding
from .parse_utils import (
    find_matching_brace,
    fix_array_bracket_spacing,
    fix_pointer_spacing,
)
from .parser_anonymous_processor import AnonymousTypedefProcessor
from .parser_tokenizer import (
    CTokenizer,
    StructureFinder,
    TokenType,
    find_enum_values,
    find_struct_members,
    parse_declaration,
    split_top_level,
)
from .preprocessor import ConditionalError, PreprocessorManager

INCLUDE_FILENAME_RE = re.compile(r'[<"\']([^>\'\"]+)[>\'\"]')

if TYPE_CHECKING:
    from ..config import Config
    from ..models import Alias


class DuplicateFilenameError(RuntimeError):
    """Two distinct source files cannot share a model key."""


class CParser:
    """C/C++ parser for extracting structural information from source code using tokenization"""

    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.tokenizer = CTokenizer()
        self.preprocessor = PreprocessorManager()

    def parse_project(
        self, source_folder: str, recursive_search: bool = True, config: "Config" = None
    ) -> ProjectModel:
        """Parse a C/C++ project and return a model"""
        # Enhanced source path validation
        if not source_folder or not isinstance(source_folder, str):
            raise ValueError(f"Source folder must be a non-empty string, got: {type(source_folder)}")
        
        if not source_folder.strip():
            raise ValueError("Source folder cannot be empty or whitespace")
        
        try:
            source_folder_path = Path(source_folder).resolve()
        except (OSError, RuntimeError) as e:
            raise ValueError(f"Failed to resolve source folder path '{source_folder}': {e}")

        if not source_folder_path.exists():
            # Provide helpful error message with suggestions
            error_msg = f"Source folder not found: {source_folder_path}"
            
            # Check if it's a relative path issue
            if not Path(source_folder).is_absolute():
                current_dir = Path.cwd()
                error_msg += f"\nCurrent working directory: {current_dir}"
                error_msg += f"\nTried to resolve relative path: {source_folder}"
            
            # Check if parent directory exists
            parent_dir = source_folder_path.parent
            if parent_dir.exists():
                error_msg += f"\nParent directory exists: {parent_dir}"
                # List contents of parent directory
                try:
                    contents = [item.name for item in parent_dir.iterdir() if item.is_dir()]
                    if contents:
                        error_msg += f"\nAvailable directories in parent: {', '.join(contents[:10])}"
                        if len(contents) > 10:
                            error_msg += f" (and {len(contents) - 10} more)"
                except (OSError, PermissionError):
                    error_msg += "\nCannot list parent directory contents (permission denied)"
            else:
                error_msg += f"\nParent directory does not exist: {parent_dir}"
            
            raise ValueError(error_msg)

        if not source_folder_path.is_dir():
            raise ValueError(f"Source folder must be a directory, got: {source_folder_path} (is_file: {source_folder_path.is_file()})")

        # Check if directory is readable
        try:
            source_folder_path.iterdir()
        except PermissionError:
            raise ValueError(f"Permission denied accessing source folder: {source_folder_path}")
        except OSError as e:
            raise ValueError(f"Error accessing source folder '{source_folder_path}': {e}")

        self.logger.info("Parsing project: %s", source_folder_path)

        # Find all C/C++ files in the project
        try:
            all_c_files = self._find_c_files(source_folder_path, recursive_search)
        except OSError as e:
            raise ValueError(f"Error searching for C/C++ files in '{source_folder_path}': {e}")
        
        self.logger.info("Found %d C/C++ files", len(all_c_files))

        # Apply file filtering based on configuration
        c_files = []
        if config:
            for file_path in all_c_files:
                if config._should_include_file(file_path.relative_to(source_folder_path).as_posix()):
                    c_files.append(file_path)
                    self.logger.debug(
                        "Included file after filtering: %s", file_path.name
                    )
                else:
                    self.logger.debug(
                        "Excluded file after filtering: %s", file_path.name
                    )
        else:
            c_files = all_c_files

        self.logger.info("After filtering: %d C/C++ files", len(c_files))

        # Parse each file using filename as key for simplified tracking
        files = {}
        failed_files = []

        for file_path in c_files:
            try:
                # Use relative path for tracking and filename as key
                relative_path = file_path.relative_to(source_folder_path).as_posix()
                file_model = self.parse_file(
                    file_path, relative_path, defines=getattr(config, "defines", None)
                )

                # Use filename as key (filenames are guaranteed to be unique)
                if file_model.name in files:
                    raise DuplicateFilenameError(
                        f"Duplicate filename detected: '{file_model.name}' from '{file_path}'. "
                        f"Already seen from '{files[file_model.name].file_path}'."
                    )
                files[file_model.name] = file_model

                self.logger.debug("Successfully parsed: %s", relative_path)

            except ConditionalError as e:
                raise ConditionalError(f"{file_path}: {e}") from e
            except (OSError, ValueError) as e:
                self.logger.warning("Failed to parse %s: %s", file_path, e)
                failed_files.append(str(file_path))

        if failed_files:
            error_msg = (
                f"Failed to parse {len(failed_files)} files: {failed_files}. "
                "Stopping model processing."
            )
            self.logger.error(error_msg)
            raise RuntimeError(error_msg)

        model = ProjectModel(
            project_name=source_folder_path.name,
            source_folder=str(source_folder_path),
            files=files,
        )

        # Update all uses fields across the entire project
        model.update_uses_fields()

        self.logger.info("Parsing complete. Parsed %d files successfully.", len(files))
        return model

    def parse_file(
        self, file_path: Path, relative_path: str, defines=None
    ) -> FileModel:
        """Parse a single C/C++ file and return a file model using tokenization"""
        self.logger.debug("Parsing file: %s", file_path)

        # Detect encoding
        encoding = self._detect_encoding(file_path)

        # Read file content
        with open(file_path, "r", encoding=encoding) as f:
            content = f.read()

        # Tokenize the content
        tokens = self.tokenizer.tokenize(content)
        self.logger.debug("Tokenized file into %d tokens", len(tokens))

        # Process preprocessor directives
        if defines is None:
            self.preprocessor.add_defines_from_content(tokens)
            processed_tokens = self.preprocessor.process_file(tokens)
        else:
            processed_tokens = self.preprocessor.process_conditional(tokens, defines)
        self.logger.debug(
            "Preprocessor processed %d tokens -> %d tokens",
            len(tokens),
            len(processed_tokens),
        )

        # Filter out whitespace and comments for structure finding
        filtered_tokens = self.tokenizer.filter_tokens(processed_tokens)
        structure_finder = StructureFinder(filtered_tokens)

        # Keep a single token coordinate system. Re-scanning the original file
        # for each declaration makes large generated headers quadratic.
        file_model = FileModel(
            file_path=str(file_path),
            relative_path=relative_path,
            structs=self._parse_records(structure_finder, Struct),
            enums=self._parse_enums_with_tokenizer(structure_finder),
            unions=self._parse_records(structure_finder, Union),
            functions=self._parse_functions_with_tokenizer(structure_finder),
            globals=self._parse_globals_with_tokenizer(filtered_tokens),
            includes=set(self._parse_includes_with_tokenizer(filtered_tokens)),
            macros=self._parse_macros_with_tokenizer(filtered_tokens),
            aliases=self._parse_aliases_with_tokenizer(filtered_tokens),
        )

        # Process anonymous typedefs after initial parsing
        anonymous_processor = AnonymousTypedefProcessor()
        anonymous_processor.process_file_model(file_model)

        return file_model

    @staticmethod
    def _typedef_tag(tokens, start):
        """Read a tag at its declaration, where it is unambiguous and already indexed."""
        if start and tokens[start - 1].type == TokenType.TYPEDEF:
            start -= 1
        if (
            start + 2 < len(tokens)
            and tokens[start].type == TokenType.TYPEDEF
            and tokens[start + 2].type == TokenType.IDENTIFIER
        ):
            return tokens[start + 2].value
        return ""

    def _parse_records(self, finder, record_type):
        tokens = finder.tokens
        definitions = finder.find_structs() if record_type is Struct else finder.find_unions()
        records = {}
        for start, end, name in definitions:
            if end >= len(tokens):
                continue  # Incomplete declaration at EOF.
            name = name or f"__anonymous_{record_type.__name__.lower()}__"
            records[name] = record_type(
                name,
                find_struct_members(tokens, start, end),
                tag_name=self._typedef_tag(tokens, start),
            )
        return records

    def _parse_enums_with_tokenizer(self, finder) -> Dict[str, Enum]:
        tokens = finder.tokens
        enums = {}
        for start, end, name in finder.find_enums():
            if end >= len(tokens):
                continue
            values = []
            for item in find_enum_values(tokens, start, end):
                key, _, value = item.partition("=")
                if key.strip():
                    values.append(EnumValue(key.strip(), value.strip() or None))
            name = name or "__anonymous_enum__"
            enums[name] = Enum(name, values, tag_name=self._typedef_tag(tokens, start))
        return enums

    def _parse_functions_with_tokenizer(self, finder) -> List[Function]:
        functions = []
        for start, end, name, return_type, declaration, inline in finder.find_functions():
            parameters = self._parse_function_parameters(finder.tokens, start, end, name)
            functions.append(
                Function(
                    name,
                    return_type,
                    parameters,
                    is_static="static" in return_type.split(),
                    is_declaration=declaration,
                    is_inline=inline,
                )
            )
        return functions

    def _parse_globals_with_tokenizer(self, tokens) -> List[Field]:
        """Collect complete, top-level declarations, skipping function bodies."""
        result = []
        declaration = []
        i = 0
        while i < len(tokens):
            token = tokens[i]
            i += 1
            if token.type in (TokenType.INCLUDE, TokenType.DEFINE, TokenType.PREPROCESSOR):
                continue
            if token.type == TokenType.LBRACE:
                # Initializer braces belong to the declaration. Struct bodies
                # and function bodies must never contribute locals to globals.
                end = find_matching_brace(tokens, i - 1)
                if end is None:
                    break
                # Retain the tag for objects declared after a record definition.
                tagged_record = (
                    len(declaration) >= 2
                    and declaration[-2].type in (TokenType.STRUCT, TokenType.UNION, TokenType.ENUM)
                    and declaration[-1].type == TokenType.IDENTIFIER
                )
                if any(t.type == TokenType.ASSIGN for t in declaration):
                    declaration.extend(tokens[i - 1 : end + 1])
                elif not tagged_record and declaration and declaration[0].type != TokenType.TYPEDEF:
                    declaration.clear()
                i = end + 1
            elif token.type == TokenType.SEMICOLON:
                if declaration and declaration[0].type != TokenType.TYPEDEF:
                    result.extend(parse_declaration(declaration))
                declaration.clear()
            else:
                declaration.append(token)
        return result

    def _parse_includes_with_tokenizer(self, tokens) -> List[str]:
        """Parse #include directives using tokenizer"""
        includes = []

        for token in tokens:
            if token.type == TokenType.INCLUDE:
                match = INCLUDE_FILENAME_RE.search(token.value)
                if match:
                    includes.append(match.group(1))

        return includes

    def _parse_macros_with_tokenizer(self, tokens) -> List[str]:
        """Parse macro definitions using tokenizer"""
        return list(dict.fromkeys(t.value.strip() for t in tokens if t.type == TokenType.DEFINE))

    def _parse_aliases_with_tokenizer(self, tokens) -> Dict[str, "Alias"]:
        """Parse type aliases (primitive or derived typedefs) using tokenizer"""
        from ..models import Alias

        aliases = {}
        start = None
        depth = 0
        for index, token in enumerate(tokens):
            if token.type == TokenType.LBRACE:
                depth += 1
            elif token.type == TokenType.RBRACE:
                depth -= 1
            elif depth == 0 and token.type == TokenType.TYPEDEF:
                start = index + 1
            elif depth == 0 and token.type == TokenType.SEMICOLON and start is not None:
                declaration = tokens[start:index]
                start = None
                if not declaration:
                    continue
                if declaration[0].type in (TokenType.STRUCT, TokenType.UNION, TokenType.ENUM):
                    # An inline record definition already supplies the primary type.
                    tagged = len(declaration) > 1 and declaration[1].type == TokenType.IDENTIFIER
                    body = 2 if tagged else 1
                    end = find_matching_brace(declaration, body)
                    if end is not None:
                        tail = declaration[end + 1:]
                        if len(tail) < 3 or tail[1].type != TokenType.COMMA:
                            continue
                        declaration = [tail[0], *tail[2:]]
                for field in parse_declaration(declaration, typedef=True):
                    aliases[field.name] = Alias(name=field.name, original_type=field.type, uses=[])
        return aliases

    def _find_c_files(
        self, source_folder_path: Path, recursive_search: bool
    ) -> List[Path]:
        """Find all C/C++ files in the source folder"""
        c_extensions = {".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hxx"}
        excluded = {"__pycache__", "node_modules"}
        files = []

        def search_error(error):
            raise error

        # A single pruned walk also allows a project under a hidden parent
        # directory, e.g. /home/me/.worktrees/project.
        for directory, children, names in os.walk(source_folder_path, onerror=search_error):
            children[:] = [
                name for name in children
                if recursive_search and not name.startswith(".") and name not in excluded
            ]
            for name in names:
                if name.startswith(".") or Path(name).suffix not in c_extensions:
                    continue
                path = Path(directory) / name
                if path.is_file():
                    files.append(path)
        return sorted(files)

    def _detect_encoding(self, file_path: Path) -> str:
        """Detect file encoding with platform-aware fallbacks"""
        return detect_file_encoding(file_path)

    def _parse_function_parameters(self, tokens, start_pos, end_pos, func_name):
        """Parse one signature, keeping callback arguments and array extents intact."""
        start = next(
            i for i in range(start_pos, end_pos)
            if tokens[i].value == func_name and tokens[i + 1].type == TokenType.LPAREN
        ) + 2
        depth = 1
        end = start
        while end <= end_pos:
            if tokens[end].type == TokenType.LPAREN:
                depth += 1
            elif tokens[end].type == TokenType.RPAREN:
                depth -= 1
                if not depth:
                    break
            end += 1

        if end == start or (end == start + 1 and tokens[start].value == "void"):
            return []
        parameters = []
        for part in split_top_level(tokens[start:end], ","):
            if not part:
                continue
            if "".join(t.value for t in part) == "...":
                parameters.append(Field("...", "..."))
                continue
            fields = parse_declaration(part, parameter=True)
            if fields:
                field = fields[0]
                field.type = fix_pointer_spacing(field.type)
                parameters.append(field)
            else:
                type_text = fix_array_bracket_spacing(" ".join(t.value for t in part))
                parameters.append(Field("unnamed", fix_pointer_spacing(type_text)))
        return parameters


class Parser:
    """Main parser class for Step 1: Parse C code files and generate model.json"""

    def __init__(self):
        self.c_parser = CParser()
        self.logger = logging.getLogger(__name__)

    def parse(
        self,
        source_folders: "List[str]",
        output_file: str = "model.json",
        recursive_search: bool = True,
        config: "Config" = None,
    ) -> str:
        """Parse C/C++ projects and generate model.json

        Args:
            source_folders: List of source folder directories within the project
            output_file: Path to the output model.json file
            recursive_search: Whether to search subdirectories recursively
            config: Configuration object for filtering and processing

        Returns:
            Path to the generated model.json file
        """
        model = self.parse_model(source_folders, recursive_search, config)
        try:
            model.save(output_file)
        except (OSError, ValueError) as e:
            raise RuntimeError(f"Failed to save model to {output_file}: {e}") from e
        self.logger.info("Step 1 complete! Model saved to: %s", output_file)
        return output_file

    def parse_model(
        self,
        source_folders: List[str],
        recursive_search: bool = True,
        config: "Config" = None,
    ) -> ProjectModel:
        """Build and verify a project without writing intermediate files."""
        # Enhanced validation for source_folders
        if not isinstance(source_folders, list):
            raise TypeError(f"source_folders must be a list of strings, got: {type(source_folders)}")

        if not source_folders:
            raise ValueError("At least one source folder must be provided")

        # Validate all items are strings and not empty
        for i, folder in enumerate(source_folders):
            if not isinstance(folder, str):
                raise TypeError(f"All source folders must be strings, got {type(folder)} at index {i}: {folder}")
            if not folder.strip():
                raise ValueError(f"Source folder at index {i} cannot be empty or whitespace: {repr(folder)}")

        self.logger.info(
            f"Step 1: Parsing C/C++ project with {len(source_folders)} source folders"
        )

        # Get project name from config or use default
        project_name = (
            getattr(config, "project_name", "C_Project") if config else "C_Project"
        )

        # Parse each source folder and combine results
        all_files = {}
        total_structs = 0
        total_enums = 0
        total_functions = 0
        failed_folders = []

        for i, source_folder in enumerate(source_folders):
            self.logger.info(
                f"Parsing source folder {i+1}/{len(source_folders)}: {source_folder}"
            )

            try:
                # Parse the individual source folder
                model = self.c_parser.parse_project(
                    source_folder, recursive_search, config
                )

                for name, file_model in model.files.items():
                    previous = all_files.get(name)
                    if previous is not None and previous.file_path != file_model.file_path:
                        raise DuplicateFilenameError(
                            f"Duplicate filename detected: '{name}' from "
                            f"'{file_model.file_path}' and '{previous.file_path}'. "
                            "Use file_filters to select one relative path."
                        )
                    all_files.setdefault(name, file_model)

                # Update totals
                total_structs += sum(len(f.structs) for f in model.files.values())
                total_enums += sum(len(f.enums) for f in model.files.values())
                total_functions += sum(len(f.functions) for f in model.files.values())

                self.logger.info(
                    f"Successfully parsed source folder {source_folder}: {len(model.files)} files"
                )

            except (ConditionalError, DuplicateFilenameError):
                raise
            except Exception as e:
                self.logger.error(
                    "Failed to parse source folder %s: %s", source_folder, e
                )
                failed_folders.append((source_folder, str(e)))
                
                # If this is the only source folder, re-raise the error
                if len(source_folders) == 1:
                    raise
                
                # For multiple source folders, continue with others but log the failure
                self.logger.warning(
                    "Continuing with other source folders despite failure in %s", source_folder
                )

        # If all source folders failed, raise an error
        if failed_folders and len(failed_folders) == len(source_folders):
            error_msg = "All source folders failed to parse:\n"
            for folder, error in failed_folders:
                error_msg += f"  - {folder}: {error}\n"
            raise RuntimeError(error_msg)

        # If some folders failed, log a warning
        if failed_folders:
            self.logger.warning(
                f"Failed to parse {len(failed_folders)} out of {len(source_folders)} source folders"
            )

        # Create combined project model
        combined_model = ProjectModel(
            project_name=project_name,
            source_folder=(
                ",".join(source_folders)
                if len(source_folders) > 1
                else source_folders[0]
            ),
            files=all_files,
        )

        # Update all uses fields across the entire combined project
        combined_model.update_uses_fields()

        # Keep template iteration identical to a staged run via model.json.
        combined_model.files = dict(sorted(combined_model.files.items()))
        for file in combined_model.files.values():
            file.structs = dict(sorted(file.structs.items()))
            file.enums = dict(sorted(file.enums.items()))
            file.unions = dict(sorted(file.unions.items()))
            file.aliases = dict(sorted(file.aliases.items()))
            file.functions.sort(key=lambda f: f.name)
            file.globals.sort(key=lambda f: f.name)
            file.macros.sort()
            file.anonymous_relationships = {
                name: sorted(children)
                for name, children in sorted(file.anonymous_relationships.items())
            }

        # Step 1.5: Verify model sanity
        self.logger.info("Step 1.5: Verifying model sanity...")
        from .verifier import ModelVerifier

        verifier = ModelVerifier()
        is_valid, issues = verifier.verify_model(combined_model)

        if not is_valid:
            self.logger.warning(
                f"Model verification found {len(issues)} issues - model may contain parsing errors"
            )
            # Continue processing but warn about potential issues
        else:
            self.logger.info("Model verification passed - all values look sane")

        self.logger.info(
            f"Found {len(all_files)} total files across {len(source_folders)} source folder(s)"
        )

        # Print summary
        self.logger.info(
            f"Summary: {total_structs} structs, {total_enums} enums, "
            f"{total_functions} functions"
        )

        return combined_model
