import gc
import weakref
from unittest.mock import patch

import pytest
from gyldan import KeyMap, ObjectHandle, QueryKey, current, instance_id, query
from gyldan_core import HandleEnum, NotAcceptable, NotAllowed, NotThere, PropertyKey
from gyldan_core import PropertyType as T
from gyldan_core import PropertyValue as V
from gyldan_core.validation import value as subject
from gyldan_testing import MemoryStorage


def test_concept_and_property_are_objects_and_data_are_generated(world):
    _, _, h, book, dune, _, blank, _, _ = world
    assert type(book).__name__ == "Concept"
    assert type(book.properties["title"]).__name__ == "Property"
    assert type(dune).__name__ == "Book"
    assert h.get(instance_id(dune)) is dune
    assert h.get_concept("Book") is book
    assert h.get_class("Book") is type(dune)
    assert blank.title == "untitled" and blank.tags == ()
    assert dune.serial == 1 << 200


def test_scalar_writes_transaction_noop_typed_identity_and_bigint(world):
    _, root, h, _, dune, _, _, _, _ = world
    before = h.get_version()
    with h.transaction() as tx:
        dune.pages = 413
        dune.pages = 412
    assert tx.change_number == before.layers[0].change_number
    with h.transaction():
        dune.pages = 412.0
        dune.misc = 1 << 600
    assert h.get_version().layers[0].change_number == before.layers[0].change_number + 1
    assert type(dune.pages) is float
    assert (
        root.get_instance(instance_id(dune)).get_property("misc").property_type
        is T.BIGINT
    )
    with pytest.raises(NotAllowed):
        dune.title = "outside"
    with pytest.raises(NotAcceptable), h.transaction():
        dune.pages = 1 << 100


def test_in_place_lists_maps_tagged_keys_and_removals(world):
    _, root, h, _, dune, _, _, _, _ = world
    with h.transaction():
        dune.tags.insert(1, "new")
        dune.ratings = KeyMap([(True, 1), (1, 2), (1.0, 3), ("1", 4)])
    assert dune.tags == ("sf", "new", "classic")
    assert len(dune.ratings) == 4
    assert list(dune.ratings.values()) == [1, 2, 3, 4]
    assert len(dict(dune.ratings)) == 4
    assert dune.ratings[True] == 1 and dune.ratings[1] == 2 and dune.ratings[1.0] == 3
    with h.transaction():
        dune.tags.pop(0)
        del dune.ratings[True]
    assert dune.tags == ("new", "classic")
    assert len(dune.ratings) == 3
    assert root.get_instance(instance_id(dune)).get_property_keys("tags") == (
        QueryKey(0),
        QueryKey(1),
    )
    with pytest.raises(NotAllowed):
        dune.ratings[1] = 0


@pytest.mark.parametrize("flush", [False, True])
def test_read_of_sparse_list_preserves_stored_positions(world, flush):
    _, root, h, _, dune, _, _, _, _ = world
    identity = instance_id(dune)
    child = root.create_handle(HandleEnum.OVERLAY)
    child.start_transaction()
    child.get_instance(identity).set_keyed_property("tags", 3, V("last", T.STRING))
    child.commit()
    child.merge_to_parent({PropertyKey(identity, "tags", 3)})

    stored = root.get_instance(identity)
    sparse_keys = (QueryKey(0), QueryKey(1), QueryKey(3))
    assert stored.get_property_keys("tags") == sparse_keys
    before = h.get_version()
    books = query(type(dune))
    matching = books.where(books.title == "Dune")

    with h.transaction() as tx:
        tags = dune.tags
        assert list(tags) == ["sf", "classic", "last"]
        if flush:
            assert matching.first() is dune
            assert stored.get_property_keys("tags") == sparse_keys
    assert h.get_version() == before
    assert tx.change_number == before.layers[0].change_number
    assert stored.get_property_keys("tags") == sparse_keys

    # A retained view still edits the collection in a later transaction.
    with h.transaction() as tx:
        tags.append("temporary")
        assert matching.first() is dune
        assert stored.get_property_keys("tags") == tuple(QueryKey(i) for i in range(4))
        tags.pop()
    assert h.get_version() == before
    assert tx.change_number == before.layers[0].change_number
    assert stored.get_property_keys("tags") == sparse_keys


def test_query_flush_then_revert_restores_provider_noop(world):
    _, root, h, _, dune, _, _, _, _ = world
    before = h.get_version()
    with h.transaction() as tx:
        dune.title = "changed"
        dune.tags.append("extra")
        q = query(type(dune))
        assert q.where(q.title == "changed").first() is dune
        dune.title = "Dune"
        dune.tags.pop()
    assert tx.change_number == before.layers[0].change_number
    assert root.get_instance(instance_id(dune)).get_property("title") == V(
        "Dune", T.STRING
    )


def test_revert_after_caught_query_flush_refusal_restores_all_staged_edits(world):
    _, root, h, _, dune, emma, _, _, _ = world
    root.start_transaction()
    root.get_concept("Book").define_property(
        "pages", T.NUMBER, False, validator=subject >= 0
    )
    root.commit()
    before = h.get_version()
    record = root.get_instance(instance_id(dune))
    with h.transaction() as tx:
        dune.title = "changed"
        removed_tag = dune.tags.pop()
        emma.pages = -1
        with pytest.raises(NotAcceptable, match="validator_failed"):
            query(type(dune)).first()
        assert record.get_property("title") == V("changed", T.STRING)
        assert record.get_property_keys("tags") == (QueryKey(0),)
        dune.title = "Dune"
        dune.tags.append(removed_tag)
        emma.pages = 474.0
    assert tx.change_number == before.layers[0].change_number
    assert record.get_property("title") == V("Dune", T.STRING)
    assert dune.tags == ("sf", "classic")


def test_revert_after_refused_type_change_restores_staged_default_removal(world):
    _, root, h, book, dune, _, blank, _, _ = world
    title = book.properties["title"]
    definition = root.get_instance(instance_id(title))
    before = h.get_version()
    with h.transaction() as tx:
        title.default = "untitled"
        title.property_type = "invalid"
        with pytest.raises(NotAcceptable, match="invalid_property_type"):
            query(type(dune)).first()
        with pytest.raises(NotThere):
            definition.get_property("default")
        title.property_type = "string"
    assert tx.change_number == before.layers[0].change_number
    assert definition.get_property("default") == V("untitled", T.STRING)
    assert blank.title == "untitled"


def test_rollback_after_query_flush_discards_local_and_provider_edits(world):
    _, _root, h, _, dune, _, _, _, _ = world
    before = h.get_version()
    with pytest.raises(RuntimeError, match="abort"), h.transaction():
        dune.title = "changed"
        assert list(query(type(dune)).where(query(type(dune)).title == "changed"))
        ghost = h.create("Book", title="Ghost")
        raise RuntimeError("abort")
    assert h.get_version() == before and dune.title == "Dune"
    with pytest.raises(NotThere):
        h.get(instance_id(ghost))
    with h.transaction():
        dune.title = "usable"
    assert dune.title == "usable"


def test_current_facade_ignores_edits_follows_commits_and_canonical_references(world):
    _, _, h, _, dune, _, _, frank, _ = world
    committed = current(dune)
    assert current(dune) is committed
    assert committed.author is current(frank)
    with h.transaction():
        dune.title = "new"
        dune.tags.append("pending")
        assert dune.title == "new" and committed.title == "Dune"
        assert committed.tags == ("sf", "classic")
    assert committed.title == "new"
    with pytest.raises(NotAllowed):
        committed.title = "no"


def test_cold_scalar_reference_uses_one_public_read_and_cache_hit_no_value_read(world):
    _, root, _, _, dune, _, _, frank, _ = world
    h = ObjectHandle(root)
    obj = h.get(instance_id(dune))
    original = root.reading
    calls = []

    def read(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    with (
        patch.object(root, "reading", read),
        patch.object(
            root,
            "describe_instance",
            side_effect=AssertionError("extra identification read"),
        ),
        patch.object(root, "schema", side_effect=AssertionError("extra schema read")),
        patch.object(
            root, "get_version", side_effect=AssertionError("extra version read")
        ),
    ):
        target = obj.author
        assert instance_id(target) == instance_id(frank)
        assert len(calls) == 1
    first = obj.title
    with patch(
        "gyldan_testing.reading._raw",
        side_effect=AssertionError("cached value fetched again"),
    ):
        assert obj.title == first


def test_class_data_default_and_schema_change_rules(world):
    _, _, h, book, dune, _, blank, _, _ = world
    original = type(dune)
    with h.transaction():
        book.properties["title"].default = "new default"
    assert h.get(instance_id(dune)) is dune and type(dune) is original
    assert blank.title == "new default"
    with h.transaction():
        book.properties["extra"] = h.create(
            "property", name="extra", property_type="string", required=False
        )
    revised = h.get(instance_id(dune))
    assert type(revised) is not original
    assert revised.title == "Dune" and revised.extra is None
    with pytest.raises(NotAllowed) as refused:
        _ = dune.title
    assert refused.value.reason == "definition_changed"


def test_snapshot_children_transaction_start_classes_and_independent_handles(world):
    _, _, h, book, dune, _, _, _, _ = world
    frozen = h.at(h.get_version())
    earlier = frozen.get(instance_id(dune))
    child = h.create_handle(HandleEnum.OVERLAY)
    with child.transaction():
        own = child.get(instance_id(dune))
        original = type(own)
        with h.transaction():
            book.properties["extra"] = h.create(
                "property", name="extra", property_type="string", required=False
            )
        assert (
            child.get(instance_id(dune)) is own and child.get_class("Book") is original
        )
    assert child.get_class("Book") is not original
    assert not hasattr(earlier, "extra") and earlier.title == "Dune"
    with pytest.raises(NotAllowed), frozen.transaction():
        pass


def test_rollback_error_still_cleans_object_state(world):
    _, root, h, _, dune, _, _, _, _ = world
    rollback = root.rollback

    def failed():
        rollback()
        raise RuntimeError("cleanup fault")

    with (
        patch.object(root, "rollback", failed),
        pytest.raises(ValueError, match="body fault"),
        h.transaction(),
    ):
        dune.title = "discard"
        raise ValueError("body fault")
    assert dune.title == "Dune"
    with h.transaction():
        dune.title = "okay"


def test_stale_io_failure_keeps_local_edits_and_unread_references(world):
    store, root, h, _, dune, _, _, frank, _ = world
    with (
        patch.object(
            type(root), "_prepare_publication", side_effect=OSError("injected")
        ),
        pytest.raises(OSError),
        h.transaction(),
    ):
        dune.title = "retained"
    assert dune.title == "retained" and dune.author is frank
    assert dune.pages == 412
    with pytest.raises(NotAllowed, match="stale_after_io_failure"):
        dune.title = "forbidden"
    store.close()
    with pytest.raises(NotAllowed):
        _ = dune.title


def test_closed_storage_refuses_cached_getters_and_objects_do_not_survive_cache_roots(
    world,
):
    store, _, _, _, dune, _, _, _, _ = world
    _ = dune.title
    store.close()
    with pytest.raises(NotAllowed):
        _ = dune.title
    separate = MemoryStorage()
    handle = ObjectHandle(separate.get_handle("only"))
    handle.get_class("concept")
    ref = weakref.ref(separate)
    del handle, separate
    gc.collect()
    assert ref() is None


@pytest.mark.parametrize("view", ["live", "committed", "fixed"])
def test_unknown_attribute_remains_absent_after_storage_close(world, view):
    store, _, handle, _, dune, _, _, _, _ = world
    if view == "committed":
        dune = current(dune)
    elif view == "fixed":
        dune = handle.at(handle.get_version()).get(instance_id(dune))
    assert not hasattr(dune, "unavailable_field")

    store.close()

    assert not hasattr(dune, "unavailable_field")
    with pytest.raises(AttributeError, match="unavailable_field"):
        _ = dune.unavailable_field
    with pytest.raises(NotAllowed, match="storage_closed"):
        _ = dune.title


def test_declaration_aliases_public_names_and_float_bits():
    store = MemoryStorage()
    h = ObjectHandle(store.get_handle("root"))

    class Record:
        current: int
        instance_id: str
        payload: bytes

    with h.transaction():
        h.define(Record)
    with h.transaction():
        obj = h.create("Record", current=1 << 300, instance_id="ordinary data", payload=b"\xff")
    assert obj.current == 1 << 300 and obj.instance_id == "ordinary data"
    assert obj.payload == b"\xff"
    assert {name for name in dir(type(obj)) if not name.startswith("_")} == {
        "current",
        "instance_id",
        "payload",
    }
