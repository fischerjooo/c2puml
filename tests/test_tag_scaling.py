"""Bound graph traversals when duplicate C tags appear in many files."""

import pytest

from c2puml import Field, FileModel, ProjectModel, Struct, references


def _definition(index: int) -> FileModel:
    record = Struct(f"Device{index}", tag_name="State")
    return FileModel(f"device{index}.h", structs={record.name: record})


def _consumer(index: int, *headers: str) -> FileModel:
    record = Struct(f"View{index}", fields=[Field("state", "struct State *")])
    return FileModel(
        f"view{index}.h", structs={record.name: record}, includes=set(headers)
    )


@pytest.fixture
def traversals(monkeypatch):
    original = references.reachable_files
    visits = []

    def trace(source, adjacency):
        visits.append(source)
        return original(source, adjacency)

    monkeypatch.setattr(references, "reachable_files", trace)
    return visits


@pytest.mark.parametrize("count", [1, 2])
def test_tags_in_long_chain_share_walks_without_recursion(traversals, count):
    definitions = [_definition(i) for i in range(count)]
    previous = definitions[0].name
    consumers = []
    for i in range(1500):
        header = _consumer(i, previous)
        consumers.append(header)
        previous = header.name
    # A cycle makes every consumer depend on the same definition.
    consumers[0].includes.add(previous)
    files = {f.name: f for f in [*definitions, *consumers]}
    model = ProjectModel("large", ".", files)
    model.update_uses_fields()
    assert all(
        file.structs[f"View{i}"].uses == ["Device0"] for i, file in enumerate(consumers)
    )
    assert len(traversals) == count
    if count == 1:
        return
    # Reachability is local to one pass, even when reusing the model.
    consumers[-1].includes.add(definitions[1].name)
    model.update_uses_fields()
    assert all(not file.structs[f"View{i}"].uses for i, file in enumerate(consumers))


def test_repeated_tag_groups_cannot_evict_each_other(traversals):
    groups = [(f"a{i}.h", f"b{i}.h") for i in range(6)]
    headers = {a for a, _ in groups}
    sources = {f"view{i}.c": headers for i in range(100)}
    graph = references.IncludeGraph(sources)
    for source in sources:
        for candidates in groups:
            assert graph.visible(source, candidates) == {candidates[0]}
    # Each definition is traversed at most once across the pass. Overflow
    # groups reuse one forward traversal per source.
    assert len(traversals) == len(set(traversals))
    assert len(traversals) <= references._CACHED_HEADERS + len(sources)


def test_common_tags_do_not_scan_unrelated_definitions():
    class Candidates(dict):
        def __iter__(self):
            pytest.fail("walked every candidate for a single include")

    candidates = Candidates({f"api{i}.h": i for i in range(1000)})
    graph = references.IncludeGraph({"main.c": {"api9.h"}})
    assert graph.visible("main.c", candidates) == {"api9.h"}


@pytest.mark.parametrize("count", [2, 20])
def test_sparse_and_common_tags_share_ambiguity_rules(count):
    headers = [_definition(i) for i in range(count)]
    consumers = [
        _consumer(0, "missing.h"),
        _consumer(1, "inc/device1.h", "view0.h"),
        _consumer(2, "view1.h", "device0.h"),
    ]
    files = {f.name: f for f in [*headers, *consumers]}
    ProjectModel("tags", ".", files).update_uses_fields()
    assert consumers[0].structs["View0"].uses == []
    assert consumers[1].structs["View1"].uses == ["Device1"]
    assert consumers[2].structs["View2"].uses == []
