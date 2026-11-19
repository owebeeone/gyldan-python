from __future__ import annotations

import pytest
from gyldan import ObjectHandle, concept, concept_property, folders, instance_id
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
