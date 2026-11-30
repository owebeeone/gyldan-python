from __future__ import annotations

import pytest
from gyldan import (
    ObjectHandle,
    QueryKey,
    concept,
    concept_property,
    folders,
    instance_id,
    query,
)
from gyldan_core import NotAcceptable
from gyldan_core import PropertyType as T
from gyldan_core import PropertyValue as V
from gyldan_core.validation import value
from gyldan_testing import MemoryStorage


def test_create_ontology_and_repeat_without_writes():
    backend = MemoryStorage().get_handle("main")
    handle = ObjectHandle(backend)
    folders.install_folders(handle)

    @concept(parents=("FolderEntry",))
    class Artifact:
        summary: str = concept_property(required=True)
        superseded_by: Artifact | None

    @concept
    class Task(Artifact):
        task_state: str = concept_property(required=True)
        assigned_handle: str | None = concept_property()

    with pytest.raises(TypeError, match="concept declaration"):
        Task()
    with handle.transaction():
        artifact = handle.define(Artifact)
        task = handle.define(Task)
        assert handle.define(Task) is task

    assert {key.value for key in task.properties} == {"task_state", "assigned_handle"}
    assert list(task.extends.values()) == [artifact]
    assert artifact.properties["superseded_by"].target_concept is artifact
    assert artifact.properties["summary"].required
    assert not task.properties["assigned_handle"].required
    assert issubclass(handle.get_class("Task"), handle.get_class("Artifact"))
    before = handle.get_version()
    with handle.transaction():
        assert handle.define(Artifact) is artifact
        assert handle.define(Task) is task
    assert handle.get_version() == before

    with handle.transaction():
        first = handle.create("Task", summary="first", task_state="open")
        second = handle.create("Task", summary="second", task_state="open")
        first.superseded_by = second
        folder = handle.create("Folder", name="Work")
        folders.add(folder, first)
    assert first.superseded_by is second and folders.contains(folder, first)


def test_reconcile_local_fields_types_and_validator_drift():
    backend = MemoryStorage().get_handle("main")
    handle = ObjectHandle(backend)

    @concept
    class Base:
        inherited: str

    @concept(name="Task")
    class InitialTask(Base):
        change_type: float
        remove_me: str
        rank: int = concept_property(validator=value >= 0)

    @concept
    class Task(Base):
        change_type: int
        new_field: bool
        rank: int = concept_property(validator=value > 0)

    with handle.transaction():
        handle.define(Base)
        original = handle.define(InitialTask)
    with handle.transaction():
        record = handle.create("Task", inherited="kept", remove_me="old", rank=2)
    before = handle.get_version()
    with handle.transaction():
        assert handle.define(Task) is original

    assert {key.value for key in original.properties} == {
        "change_type",
        "new_field",
        "rank",
    }
    assert original.properties["change_type"].property_type == "bigint"
    assert original.properties["rank"].validator == (value > 0).to_json()
    current = handle.get(instance_id(record))
    assert current.inherited == "kept" and current.rank == 2
    assert not hasattr(current, "remove_me")
    assert handle.at(before).get(instance_id(record)).remove_me == "old"
    with pytest.raises(NotAcceptable, match="validator_failed"), handle.transaction():
        current.rank = 0

    with handle.transaction():
        original.properties["rank"].validator = (value >= 0).to_json()
    with handle.transaction():
        handle.define(Task)
    assert original.properties["rank"].validator == (value > 0).to_json()
    before = handle.get_version()
    with handle.transaction():
        handle.define(Task)
    assert handle.get_version() == before


def test_type_change_rejects_existing_values_in_subclasses():
    backend = MemoryStorage().get_handle("main")
    handle = ObjectHandle(backend)

    @concept(name="Base")
    class InitialBase:
        count: float

    @concept
    class Child(InitialBase):
        pass

    @concept
    class Base:
        count: int
        other: bool

    with handle.transaction():
        handle.define(InitialBase)
        handle.define(Child)
    with handle.transaction():
        child = handle.create("Child", count=1)
    before = handle.get_version()
    with pytest.raises(NotAcceptable) as error, handle.transaction():
        handle.define(Base)
    assert error.value.reason == "incompatible_existing_property_value"
    assert handle.get_version() == before
    assert {key.value for key in handle.get_concept("Base").properties} == {"count"}
    assert backend.get_instance(instance_id(child)).get_property("count") == V(
        1, T.NUMBER
    )


def test_changing_a_shared_definition_is_local_to_the_declared_concept():
    backend = MemoryStorage().get_handle("main")
    handle = ObjectHandle(backend)

    @concept
    class Original:
        count: int

    @concept(name="Original")
    class Revised:
        count: int = concept_property(validator=value > 0)

    with handle.transaction():
        original = handle.define(Original)
        other = handle.create("concept", name="Other")
        shared = original.properties["count"]
        other.properties["count"] = shared

    with handle.transaction():
        handle.define(Revised)
    assert other.properties["count"] is shared
    assert shared.validator is None
    assert original.properties["count"].validator == (value > 0).to_json()


def test_caught_schema_refusal_cannot_commit_partial_declaration():
    handle = ObjectHandle(MemoryStorage().get_handle("main"))

    @concept
    class Broken:
        added: str
        wrong_validator_type: int = concept_property(validator=value == "string")

    before = handle.get_version()
    with (
        pytest.raises(NotAcceptable, match="invalid_validator"),
        handle.transaction(),
        pytest.raises(NotAcceptable, match="invalid_validator"),
    ):
        handle.define(Broken)
    assert handle.get_version() == before


@concept
class ListNote:
    text: str


def test_declare_lists_of_scalars_and_references():
    handle = ObjectHandle(MemoryStorage().get_handle("main"))

    @concept
    class Task:
        tags: list[str]
        notes: list[ListNote] | None
        follow_ups: list[Task]

    with handle.transaction():
        note_definition = handle.define(ListNote)
        task_definition = handle.define(Task)
    assert task_definition.properties["tags"].shape == "list"
    assert task_definition.properties["notes"].target_concept is note_definition
    assert task_definition.properties["follow_ups"].target_concept is task_definition

    before = handle.get_version()
    with handle.transaction():
        assert handle.define(Task) is task_definition
    assert handle.get_version() == before

    with handle.transaction():
        first = handle.create("ListNote", text="first")
        second = handle.create("ListNote", text="second")
        follow_up = handle.create("Task")
        task = handle.create("Task", tags=["triage"], notes=[first])
        task.tags.append("reviewed")
        task.notes.append(second)
        task.follow_ups.append(follow_up)

    assert list(task.tags) == ["triage", "reviewed"]
    assert list(task.notes) == [first, second]
    assert list(task.follow_ups) == [follow_up]
    tasks = query(handle.get_class("Task"))
    assert list(tasks.where(tasks.notes.contains(second))) == [task]


def test_reconcile_an_existing_list_without_discarding_entries():
    handle = ObjectHandle(MemoryStorage().get_handle("main"))

    @concept
    class Task:
        tags: list[str]

    @concept(name="Task")
    class NumericTags:
        tags: list[int]

    @concept(name="Task")
    class ScalarTag:
        tags: str

    with handle.transaction():
        definition = handle.create("concept", name="Task")
        definition.properties["tags"] = handle.create(
            "property",
            name="tags",
            property_type="unknown",
            required=False,
            shape="list",
            element_type="string",
        )
    with handle.transaction():
        task = handle.create("Task", tags=["kept"])

    before = handle.get_version()
    with handle.transaction():
        assert handle.define(Task) is definition
    assert handle.get_version() == before
    assert list(task.tags) == ["kept"]

    with pytest.raises(NotAcceptable) as error, handle.transaction():
        handle.define(NumericTags)
    assert error.value.reason == "incompatible_existing_property_value"
    with pytest.raises(NotAcceptable) as error, handle.transaction():
        handle.define(ScalarTag)
    assert error.value.reason == "declaration_shape_mismatch"
    assert handle.get_version() == before
    assert list(task.tags) == ["kept"]

    with handle.transaction():
        task.tags.clear()
    with handle.transaction():
        handle.define(NumericTags)
    assert definition.properties["tags"].shape == "list"

    with handle.transaction():
        handle.get(instance_id(task)).tags.append(7)
    assert list(handle.get(instance_id(task)).tags) == [7]



def test_declare_maps_of_scalars_and_references():
    handle = ObjectHandle(MemoryStorage().get_handle("main"))

    @concept
    class Task:
        scores: dict[QueryKey, int]
        notes: dict[QueryKey, ListNote] | None

    with handle.transaction():
        note_definition = handle.define(ListNote)
        task_definition = handle.define(Task)
    assert task_definition.properties["scores"].shape == "map"
    assert task_definition.properties["notes"].target_concept is note_definition

    before = handle.get_version()
    with handle.transaction():
        assert handle.define(Task) is task_definition
    assert handle.get_version() == before

    with handle.transaction():
        first = handle.create("ListNote", text="first")
        second = handle.create("ListNote", text="second")
        task = handle.create("Task", notes={"first": first})
        task.notes[2] = second
        for index, raw_key in enumerate((True, 1, 1.0, "1")):
            task.scores[raw_key] = index

    assert dict(task.scores) == {
        QueryKey(True): 0,
        QueryKey(1): 1,
        QueryKey(1.0): 2,
        QueryKey("1"): 3,
    }
    assert task.notes[2] == second
    tasks = query(handle.get_class("Task"))
    assert list(tasks.where(tasks.notes.contains(second))) == [task]


def test_reconcile_an_existing_map_without_discarding_entries():
    handle = ObjectHandle(MemoryStorage().get_handle("main"))

    @concept
    class Task:
        values: dict[QueryKey, str]

    @concept(name="Task")
    class NumericValues:
        values: dict[QueryKey, int]

    @concept(name="Task")
    class ListValues:
        values: list[str]

    with handle.transaction():
        definition = handle.create("concept", name="Task")
        definition.properties["values"] = handle.create(
            "property",
            name="values",
            property_type="unknown",
            required=False,
            shape="map",
            value_type="string",
        )
    with handle.transaction():
        task = handle.create("Task", values={True: "kept"})

    before = handle.get_version()
    with handle.transaction():
        assert handle.define(Task) is definition
    assert handle.get_version() == before
    assert task.values[True] == "kept"

    with pytest.raises(NotAcceptable) as error, handle.transaction():
        handle.define(NumericValues)
    assert error.value.reason == "incompatible_existing_property_value"
    with pytest.raises(NotAcceptable) as error, handle.transaction():
        handle.define(ListValues)
    assert error.value.reason == "declaration_shape_mismatch"
    assert handle.get_version() == before
    assert task.values[True] == "kept"

    with handle.transaction():
        del task.values[True]
    with handle.transaction():
        handle.define(NumericValues)
    assert definition.properties["values"].shape == "map"
    with handle.transaction():
        handle.get(instance_id(task)).values["score"] = 7
    assert dict(handle.get(instance_id(task)).values) == {QueryKey("score"): 7}


@pytest.mark.parametrize(("shape", "annotation"), [
    ("list", list[str]),
    ("map", dict[QueryKey, str]),
])
def test_declare_type_for_an_existing_empty_collection(shape, annotation):
    backend = MemoryStorage().get_handle("main")
    handle = ObjectHandle(backend)
    declaration = concept(type("Task", (), {"__annotations__": {"values": annotation}}))
    with handle.transaction():
        definition = handle.create("concept", name="Task")
        definition.properties["values"] = handle.create(
            "property", name="values", property_type="unknown", required=False, shape=shape,
        )
    with handle.transaction():
        record_id = backend.get_concept("Task").create_instance()

    with handle.transaction():
        assert handle.define(declaration) is definition

    assert definition.properties["values"].property_type == "string"
    version = handle.get_version()
    with handle.transaction():
        assert handle.define(declaration) is definition
    assert handle.get_version() == version

    with handle.transaction():
        record = handle.get(record_id)
        if shape == "list":
            record.values.append("saved")
        else:
            record.values["key"] = "saved"
    record = handle.get(record_id)
    assert record.values[0 if shape == "list" else "key"] == "saved"


def test_map_declaration_requires_tagged_keys():
    handle = ObjectHandle(MemoryStorage().get_handle("main"))

    @concept
    class Task:
        scores: dict[str, int]

    before = handle.get_version()
    with pytest.raises(NotAcceptable, match="use QueryKey") as error, handle.transaction():
        handle.define(Task)
    assert error.value.reason == "unsupported_annotation"
    assert handle.get_version() == before
