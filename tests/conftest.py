import os

import pytest
from gyldan import ObjectHandle
from gyldan_testing import MemoryStorage

os.environ.setdefault("ASTICHI_LOWER_ENGINE", "python")


@pytest.fixture
def world():
    store = MemoryStorage()
    root = store.get_handle("root")
    objects = ObjectHandle(root)
    with objects.transaction():
        person = objects.create("concept", name="Person")
        person.properties["name"] = objects.create(
            "property", name="name", property_type="string", required=False
        )
        book = objects.create("concept", name="Book")
        for name, kind, shape in (
            ("title", "string", None),
            ("pages", "number", None),
            ("serial", "bigint", None),
            ("tags", "string", "list"),
            ("ratings", "number", "map"),
            ("misc", "unknown", "scalar"),
        ):
            metadata = {} if shape is None else {"shape": shape}
            if name == "title":
                metadata["default"] = "untitled"
            book.properties[name] = objects.create(
                "property", name=name, property_type=kind, required=False, **metadata
            )
    with objects.transaction():
        book.properties["author"] = objects.create(
            "property",
            name="author",
            property_type="concept_instance",
            required=False,
            target_concept=person,
        )
        book.properties["editors"] = objects.create(
            "property",
            name="editors",
            property_type="concept_instance",
            required=False,
            shape="list",
            target_concept=person,
        )
        book.properties["contributors"] = objects.create(
            "property",
            name="contributors",
            property_type="concept_instance",
            required=False,
            shape="map",
            target_concept=person,
        )
    with objects.transaction():
        frank = objects.create("Person", name="Frank")
        jane = objects.create("Person", name="Jane")
        dune = objects.create(
            "Book",
            title="Dune",
            pages=412,
            serial=1 << 200,
            tags=["sf", "classic"],
            author=frank,
        )
        emma = objects.create(
            "Book", title="Emma", pages=474.0, tags=["classic"], author=jane
        )
        blank = objects.create("Book")
    return store, root, objects, book, dune, emma, blank, frank, jane
