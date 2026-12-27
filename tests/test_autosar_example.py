"""Regression checks for the same project that ships in Studio and the gallery."""

import shutil
from pathlib import Path

from c2puml import Project

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "autosar"


def view(profile, folder=EXAMPLE):
    return Project.load(folder / "c2puml.yaml", profile=profile).run().single()


def test_public_headers_and_standard_types():
    dependencies = view("dependencies")
    includes = view("includes")
    for diagram in (dependencies, includes):
        for module in ("CSM", "CRYIF", "CRYPTO"):
            assert f"HEADER_{module} --> HEADER_STD_TYPES" in diagram
            assert f"HEADER_{module} --> HEADER_RTE_CSM_TYPE" in diagram
        assert "HEADER_RTE_CSM_TYPE --> HEADER_STD_TYPES" in diagram
        assert "HEADER_STD_TYPES --> HEADER_PLATFORM_TYPES" in diagram
    assert "CSM --> HEADER_CRYIF" in includes
    assert "CRYIF --> HEADER_CRYPTO" in includes
    assert "Std_ReturnType = uint8" in dependencies
    assert "uint32 = uint32_t" in dependencies
    assert "E_NOT_OK = 0x01u" in dependencies
    assert "Csm_Hash() : Std_ReturnType" in dependencies


def test_job_links_and_module_interfaces():
    types = view("types")
    for name in ("JOBACTION", "JOBCONFIG"):
        assert f"TYPEDEF_CRYPTO_JOBTYPE --> TYPEDEF_CRYPTO_{name}TYPE" in types
    for name in ("DATAINPUT", "DATAOUTPUT"):
        assert f"TYPEDEF_CRYPTO_JOBACTIONTYPE --> TYPEDEF_CRYPTO_{name}TYPE" in types
    api = Project.load(EXAMPLE / "c2puml.yaml", profile="api").run().diagrams
    assert len(api) == 4
    assert "Csm_Hash(" in api["Csm-api.puml"]
    assert "CryIf_ProcessJob(" in api["CryIf-api.puml"]
    assert "Crypto_ProcessJob(" in api["Crypto-api.puml"]
    assert "Crypto_MainFunction(" in api["SchM_Crypto-api.puml"]


def test_edits_change_only_the_matching_source_facts(tmp_path):
    folder = shutil.copytree(
        EXAMPLE, tmp_path / "demo", ignore=shutil.ignore_patterns("output")
    )
    before = view("architecture", folder)
    source = folder / "Csm" / "Csm.c"
    header = source.with_suffix(".h")
    source.write_text(
        source.read_text().replace('#include "CryIf.h"', '#include "Demo.h"')
    )
    header.write_text(
        header.read_text()
        .replace('#include "Std_Types.h"', "")
        .replace("Csm_Hash(", "Csm_NewOperation(")
    )
    after = view("architecture", folder)
    assert "CSM --> HEADER_CRYIF" in before and "CSM --> HEADER_CRYIF" not in after
    assert "CSM --> HEADER_DEMO" not in before and "CSM --> HEADER_DEMO" in after
    assert "CRYIF --> HEADER_CRYPTO" in after
    assert "Csm_Hash()" in before and "Csm_Hash()" not in after
    assert "Csm_NewOperation()" in after
    assert "HEADER_CSM --> HEADER_STD_TYPES" not in view("dependencies", folder)
    types = folder / "Shared" / "Rte_Csm_Type.h"
    types.write_text(
        types.read_text().replace("Crypto_JobActionType *action;", "uint32 state;")
    )
    updated = view("types", folder)
    assert "state : uint32" in updated
    assert "TYPEDEF_CRYPTO_JOBTYPE --> TYPEDEF_CRYPTO_JOBACTIONTYPE" not in updated


def test_new_module_and_macro_appear_without_changes_to_templates(tmp_path):
    folder = shutil.copytree(
        EXAMPLE, tmp_path / "demo", ignore=shutil.ignore_patterns("output")
    )
    (folder / "Demo" / "Other.c").write_text('#include "Other.h"\nvoid ping(void) {}')
    (folder / "Demo" / "Other.h").write_text("void ping(void);")
    diagram = view("architecture", folder)
    assert "OTHER --> HEADER_OTHER" in diagram
    assert "ping()" in diagram
    standard = folder / "Shared" / "Std_Types.h"
    standard.write_text(standard.read_text() + "\n#define E_LIMIT (2u + 3u)\n")
    assert "E_LIMIT = (2u + 3u)" in view("dependencies", folder)


def test_standalone_transformation_preserves_job_links():
    renamed = (
        Project.load(
            EXAMPLE / "c2puml.yaml",
            profile="types",
            transformations=EXAMPLE / "transformations.yaml",
        )
        .run()
        .single()
    )
    assert "Crypto_JobActionType" not in renamed
    assert "action : JobAction *" in renamed
    assert "TYPEDEF_JOB --> TYPEDEF_JOBACTION" in renamed
    assert "TYPEDEF_JOBACTION --> TYPEDEF_DATAOUTPUT" in renamed
