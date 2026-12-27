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


def test_scenario_and_source_edits(tmp_path):
    folder = shutil.copytree(
        EXAMPLE, tmp_path / "demo", ignore=shutil.ignore_patterns("output")
    )
    header = folder / "Csm" / "Csm.h"
    text = header.read_text().replace("CSM_JOB_ASYNC 11u", "CSM_JOB_ASYNC 45u")
    header.write_text(text.replace('#include "Std_Types.h"', ""))
    assert "HEADER_CSM --> HEADER_STD_TYPES" not in view("dependencies", folder)
    architecture = view("architecture", folder)
    assert "DEMO --> CSM : Hash jobs 10 / 45" in architecture
    assert "CSM --> CRYIF : Channel 20" in architecture
    assert "CRYIF --> CRYPTO : Object 30" in architecture
    sequence = view("sequence", folder)
    calls = [
        "Csm_Hash(job 45)",
        "CryIf_ProcessJob",
        "Crypto_ProcessJob",
        "Crypto_MainFunction",
        "CryIf_CallbackNotification",
        "Csm_CallbackNotification",
        "Demo_HashComplete",
    ]
    positions = [sequence.index(call) for call in calls]
    assert positions == sorted(positions)
    driver = folder / "Crypto" / "Crypto.c"
    driver.write_text(driver.read_text().replace("Crypto_MainFunction", "OtherTick"))
    assert "example scenario" not in view("sequence", folder)
