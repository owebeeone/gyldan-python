import ast
import importlib.util
import struct
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from unittest.mock import patch

import pytest
from gyldan import KeyMap, ObjectHandle, QueryKey, current, instance_id, query
from gyldan.generation import _FACTORIES, generate_source, property_facts
from gyldan_core import HandleEnum, NotAcceptable, NotAllowed
from gyldan_core.query import Condition as CoreCondition
from gyldan_testing import MemoryStorage


def test_reference_provider_reanalyzes_a_reused_mapping_proxy(world):
    _, root, owner, _, dune, _, _, _, _ = world
    identity = instance_id(dune)
    original = root.describe_instance(identity)
    backing = dict(original.descriptors)
    capture = replace(original, descriptors=MappingProxyType(backing))
    with patch.object(root, "describe_instance", return_value=capture):
        assert owner.get(identity) is dune
        desc = backing[capture.concept_id]
        backing[capture.concept_id] = replace(desc, python_name="RenamedBook")
        assert type(owner.get(identity)).__name__ == "RenamedBook"


def test_query_and_cold_derived_results_do_not_identify_or_fetch_schema(world):
    _, root, h, book, dune, _, _, _, _ = world
    with h.transaction():
        novel = h.create("concept", name="Novel")
        novel.extends[instance_id(book)] = book
    with h.transaction():
        actual = h.create("Novel", title="derived")
    cold = ObjectHandle(root)
    q = query(cold.get_class("Book"))
    with (
        patch.object(
            root,
            "describe_instance",
            side_effect=AssertionError("extra identity lookup"),
        ),
        patch.object(root, "schema", side_effect=AssertionError("extra schema lookup")),
        patch.object(
            root, "get_instance", side_effect=AssertionError("eager value lookup")
        ),
    ):
        results = list(q)
    derived = next(obj for obj in results if instance_id(obj) == instance_id(actual))
    assert type(derived).__name__ == "Novel"
    assert isinstance(derived, cold.get_class("Book"))
    assert cold.get(instance_id(derived)) is derived
    assert cold.get(instance_id(dune)) in results


def test_query_construction_has_no_store_reads_and_forwards_shared_ast(world):
    _, root, h, _, dune, _, _, frank, _ = world
    q = query(h.get_class("Book"))
    methods = {
        name: getattr(root, name)
        for name in (
            "reading",
            "get_version",
            "schema",
            "describe_instance",
            "concept_is_a",
        )
    }
    try:
        for name in methods:
            setattr(
                root,
                name,
                lambda *a, **k: (_ for _ in ()).throw(
                    AssertionError("query construction read")
                ),
            )
        condition = ((q.title == "Dune") | (q.pages > 500)) & (q.author == frank)
        request = q.where(condition)
        with pytest.raises(TypeError):
            bool(condition)
    finally:
        for name, method in methods.items():
            setattr(root, name, method)
    find = root.find
    seen = []

    def counted(concept, tree):
        assert isinstance(tree, CoreCondition)
        assert tree is condition._tree
        seen.append(tree)
        return find(concept, tree)

    with patch.object(root, "find", counted):
        assert request.first() is dune
    assert len(seen) == 1


def test_query_metadata_start_schema_survives_pending_edits_and_rollback(world):
    _, _root, h, book, dune, _, _, _, _ = world
    initial = h.get_class("Book")
    with h.transaction():
        book.properties["extra"] = h.create(
            "property", name="extra", property_type="string", required=False
        )
        assert query(initial).where(query(initial).title == "Dune").first() is dune
        assert h.get_class("Book") is initial
    assert h.get_class("Book") is not initial
    with h.transaction():
        pending = h.create("concept", name="Uncommitted")
        with pytest.raises((NotAcceptable, NotAllowed)):
            h.create(pending)


def test_live_scalar_default_cache_has_one_public_read_per_miss(world):
    _, root, h, book, _, _, blank, _, _ = world
    reading = root.reading
    with (
        patch.object(root, "reading", wraps=reading) as call,
        patch.object(
            root, "get_version", side_effect=AssertionError("second metadata read")
        ),
    ):
        assert blank.title == "untitled"
        assert call.call_count == 1
    with h.transaction():
        book.properties["title"].default = "updated"
    assert blank.title == "updated"
    with patch(
        "gyldan_testing.reading._raw",
        side_effect=AssertionError("cache fetched scalar"),
    ):
        assert blank.title == "updated"


def test_reference_collections_and_cross_database_validation(world):
    _, _root, h, _, dune, _, _, frank, jane = world
    with h.transaction():
        dune.editors.extend([frank, jane])
    assert dune.editors == (frank, jane)
    assert current(dune).editors == (current(frank), current(jane))
    with h.transaction():
        dune.editors.pop(0)
    assert dune.editors == (jane,)
    other = MemoryStorage()
    foreign = ObjectHandle(other.get_handle("foreign")).get_concept("concept")
    with pytest.raises(NotAcceptable, match="foreign_database"), h.transaction():
        dune.author = foreign
    with (
        pytest.raises(NotAcceptable, match="reference_target_mismatch"),
        h.transaction(),
    ):
        dune.editors.append(dune)
    assert dune.editors == (jane,)


def test_signed_zero_and_nan_payloads_are_real_changes_and_literals_are_refused(world):
    _, _root, h, _, dune, _, _, _, _ = world
    for pattern in (
        "8000000000000000",
        "0000000000000000",
        "7ff8000000000001",
        "7ff8000000000002",
    ):
        value = struct.unpack(">d", bytes.fromhex(pattern))[0]
        old = h.get_version().layers[0].change_number
        with h.transaction():
            dune.pages = value
        assert h.get_version().layers[0].change_number == old + 1
        assert struct.pack(">d", dune.pages).hex() == pattern
    q = query(type(dune))
    assert not list(q.where(q.pages.between(None, None))) or dune not in list(
        q.where(q.pages.between(None, None))
    )
    with pytest.raises(NotAcceptable, match="no_order"):
        _ = q.pages == float("nan")  # noqa: PLW0177 -- exercise query-literal rejection


def test_generated_factory_reuse_across_views_and_data_default_commits(world):
    _, root, h, book, dune, _, _, _, _ = world
    table = _FACTORIES[root.database_identity()]
    before = len(table)
    earlier = h.at(h.get_version())
    assert earlier.get_class("Book") is not type(dune)
    assert len(table) == before
    with h.transaction():
        book.properties["title"].default = "different"
    assert h.get_class("Book") is type(dune)
    assert len(table) == before


def test_generation_invalid_names_aliases_and_source_stability():
    store = MemoryStorage()
    h = ObjectHandle(store.get_handle("root"))
    with h.transaction():
        concept = h.create("concept", name="line_item", python_name="LineItem")
        concept.properties["dueDate"] = h.create(
            "property",
            name="dueDate",
            property_type="string",
            required=False,
            python_name="due_date",
        )
    cls = h.get_class("line_item")
    assert cls.__name__ == "LineItem"
    graph = h._backend.schema(instance_id(concept))
    props = property_facts(graph[instance_id(concept)], graph)
    assert props["due_date"].storage_name == "dueDate"
    first = generate_source("LineItem", props)
    assert first == generate_source("LineItem", props)
    assert isinstance(ast.parse(first), ast.Module)
    with h.transaction():
        concept.properties["bad_name"] = h.create(
            "property",
            name="bad_name",
            property_type="string",
            required=False,
            python_name="bad-name",
        )
    with pytest.raises(NotAcceptable, match="property bad_name"):
        h.get_class("line_item")


def test_bad_create_is_atomic_and_prior_edits_remain(world):
    _, _root, h, _, dune, _, _, _, _ = world
    with h.transaction():
        dune.title = "keep"
        before = tuple(instance_id(x) for x in query(type(dune)))
        with pytest.raises(NotAcceptable):
            h.create("Book", title="ghost", pages="bad")
        assert tuple(instance_id(x) for x in query(type(dune))) == before
    assert dune.title == "keep"


def test_scalar_inferred_unknown_and_map_keys_follow_query(world):
    _, _, h, _, dune, _, _, _, _ = world
    with h.transaction():
        dune.ratings = KeyMap(
            [
                (QueryKey(True), 1),
                (QueryKey(1), 2),
                (QueryKey(1.0), 3),
                (QueryKey("1"), 4),
            ]
        )
        dune.misc = True
    q = query(type(dune))
    assert list(q.where(q.ratings[True] == 1)) == [dune]
    assert list(q.where(q.ratings[1] == 2)) == [dune]
    assert list(q.where(q.ratings[1.0] == 3)) == [dune]
    assert list(q.where(q.ratings["1"] == 4)) == [dune]
    assert not list(q.where(q.misc == 1))
    assert list(q.where(q.misc == True)) == [dune]


def test_assignment_rebinds_same_database_references_to_owner_handle(world):
    _, _, h, _, dune, _, _, frank, _ = world
    other = h.create_handle(HandleEnum.OVERLAY)
    target = other.get(instance_id(frank))
    with h.transaction():
        dune.author = target
        assert dune.author is frank
    assert dune.author is frank


@pytest.mark.parametrize("in_place", [False, True])
def test_reference_collection_writes_follow_owner_view(world, in_place):
    _, _, h, _, dune, _, _, frank, jane = world
    child = h.create_handle(HandleEnum.OVERLAY)
    child_frank = child.get(instance_id(frank))
    with child.transaction():
        child_frank.name = "Child Frank"
    assert child_frank.name == "Child Frank"
    assert frank.name == "Frank"

    with h.transaction():
        if in_place:
            dune.editors.append(child_frank)
            assert dune.editors[0] is frank
            dune.editors[0] = current(child_frank)
            assert dune.editors[0] is frank
            dune.editors[:] = [child_frank, None]
            dune.contributors[True] = current(child_frank)
            dune.contributors[1] = jane
        else:
            dune.editors = [child_frank, None]
            dune.contributors = KeyMap([(True, child_frank), (1, jane)])
        assert dune.editors[0] is frank and dune.editors[0].name == "Frank"
        assert dune.editors[1] is None
        assert dune.contributors[True] is frank
        assert dune.contributors[1] is jane

    assert dune.editors == (frank, None)
    assert dune.contributors[True] is frank
    assert dune.contributors[1] is jane


def test_compiled_template_provenance_matches_sources():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "gyldan_generator_check", root / "tools" / "compile_generator.py"
    )
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    assert (root / "src" / "gyldan" / "_generated.py").read_text(
        encoding="utf-8"
    ) == driver.compile_generator()
    assert (root / "src" / "gyldan" / "_concept_definitions.py").read_text(
        encoding="utf-8"
    ) == driver.compile_concept_definitions()


def test_object_layer_never_uses_provider_private_members():
    root = Path(__file__).resolve().parents[1] / "src" / "gyldan"
    for name in ("objects.py", "query.py", "folders.py", "concepts.py"):
        source = (root / name).read_text(encoding="utf-8")
        assert "._storage" not in source and "._native" not in source
        assert "gyldan_testing" not in source
