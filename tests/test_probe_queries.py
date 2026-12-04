"""Query regression cases adapted from the MacBook prop8 probe.
The backend is Test Py and queries forward the shared typed AST.
"""

import unittest

from gyldan import KeyMap, ObjectHandle, QueryKey, concept, instance_id, query
from gyldan_core import HandleEnum, NotAcceptable, NotThere, PropertyKey
from gyldan_testing import MemoryStorage


class LibraryCase(unittest.TestCase):
    """Book and Person concepts, and three books."""

    def setUp(self):
        self.store = MemoryStorage()
        self.addCleanup(self.store.close)
        self.backend = self.store.get_handle("main")
        self.handle = ObjectHandle(self.backend)
        with self.handle.transaction():
            person = self.handle.create("concept", name="Person")
            person.properties["name"] = self.prop("name", "string")
            book = self.handle.create("concept", name="Book")
            book.properties["title"] = self.prop("title", "string")
            book.properties["pages"] = self.prop("pages", "number")
            book.properties["read"] = self.prop("read", "boolean")
            book.properties["tags"] = self.prop("tags", "string", shape="list")
            book.properties["ratings"] = self.prop("ratings", "number", shape="map")
            book.properties["isbn_13"] = self.prop(
                "isbn_13", "string", python_name="isbn"
            )
            book.properties["serial"] = self.prop("serial", "bigint")
        with self.handle.transaction():
            book.properties["author"] = self.prop(
                "author", "concept_instance", target_concept=person
            )
            book.properties["editors"] = self.prop(
                "editors",
                "concept_instance",
                shape="list",
                target_concept=person,
            )
        with self.handle.transaction():
            self.frank = self.handle.create("Person", name="Frank")
            self.jane = self.handle.create("Person", name="Jane")
            self.dune = self.handle.create(
                "Book",
                title="Dune",
                pages=412,
                read=True,
                tags=["sf", "classic"],
                ratings={"amy": 5},
                author=self.frank,
                isbn="978-0441013593",
                serial=2**100,
            )
            self.emma = self.handle.create(
                "Book",
                title="Emma",
                pages=474.0,
                tags=["classic"],
                author=self.jane,
                editors=[self.frank],
            )
            self.blank = self.handle.create("Book")
        self.Book = self.handle.get_class("Book")
        self.q = query(self.Book)

    def prop(self, name, kind, **metadata):
        return self.handle.create(
            "property", name=name, property_type=kind, required=False, **metadata
        )

    def titles(self, found):
        return sorted(book.title or "-" for book in found)


class QueryTest(LibraryCase):
    def test_bytes_containment_depends_on_the_selected_shape(self):
        @concept
        class Artifact:
            payload: bytes
            parts: list[bytes]
            attributes: dict[QueryKey, bytes]

        with self.handle.transaction():
            self.handle.define(Artifact)
        with self.handle.transaction():
            binary = self.handle.create(
                "Artifact", payload=b"\x80\x00\xff", parts=[b"\x80\x00\xff"],
                attributes={"raw": b"\x80\x00\xff"},
            )
            empty = self.handle.create("Artifact", payload=b"")
            missing = self.handle.create("Artifact")
        q = query(self.handle.get_class("Artifact"))
        self.assertEqual(binary.payload, b"\x80\x00\xff")
        self.assertEqual(list(binary.parts), [binary.payload])
        self.assertEqual(binary.attributes["raw"], binary.payload)
        self.assertEqual(list(q.where(q.payload.contains(b"\x00\xff"))), [binary])
        self.assertEqual(list(q.where(q.payload.contains(b"")).order_by(q.payload.asc())), [
            empty, binary,
        ])
        self.assertEqual(list(q.where(q.payload.missing())), [missing])
        self.assertEqual(list(q.where(q.payload > b"\x7f")), [binary])
        self.assertEqual(list(q.where(q.parts.contains(b"\xff"))), [])
        self.assertEqual(list(q.where(q.parts.contains(binary.payload))), [binary])
        self.assertEqual(list(q.where(q.parts[0].contains(b"\xff"))), [binary])
        self.assertEqual(list(q.where(q.attributes.contains(b"\xff"))), [])
        self.assertEqual(list(q.where(q.attributes["raw"].contains(b"\xff"))), [binary])
        with self.assertRaises(TypeError):
            q.payload.contains("text")

    def test_text_substring_applies_to_scalar_and_selected_entry(self):
        q = self.q
        self.assertEqual(list(q.where(q.title.contains("un"))), [self.dune])
        self.assertEqual(list(q.where(q.tags.contains("lass"))), [])
        self.assertEqual(list(q.where(q.tags[1].contains("lass"))), [self.dune])

    def test_order_by_a_typed_list_uses_python_sequence_order(self):
        @concept
        class Section:
            path: list[int]

        with self.handle.transaction():
            self.handle.define(Section)
        paths = ([1, 10], [10], [1], [2], [1, 2], [1, 2**100])
        with self.handle.transaction():
            for path in paths:
                self.handle.create("Section", path=path)
            self.handle.create("Section", path=[])
            self.handle.create("Section")
        sections = query(self.handle.get_class("Section"))
        self.assertEqual(
            [list(section.path) for section in sections.order_by(sections.path.asc())],
            [*sorted(paths), [], []],
        )

    def test_order_replaces_terms_and_preserves_filter(self):
        q = self.q
        ordered = q.order_by(q.pages.desc(), q.title.asc())
        self.assertEqual(list(ordered), [self.emma, self.dune, self.blank])
        self.assertIs(ordered.first(), self.emma)
        selected = q.where(q.pages.exists()).order_by(q.pages.asc(missing="first"))
        self.assertEqual(list(selected), [self.dune, self.emma])
        self.assertEqual(list(ordered.where(q.title.exists())), [self.emma, self.dune])
        self.assertEqual(list(ordered.order_by()), list(q))
        self.assertEqual(list(q.order_by(q["isbn"].asc())), [self.dune, *sorted(
            (self.emma, self.blank), key=instance_id
        )])

    def test_order_refuses_incompatible_terms(self):
        q = self.q
        for term in (q.tags[0], q.ratings, q.ratings["amy"], q.author, q.editors):
            with self.assertRaises(TypeError):
                term.asc()
        with self.assertRaises(ValueError):
            q.pages.asc(missing="middle")
        other = ObjectHandle(self.backend.at(self.backend.get_version()))
        with self.assertRaises(ValueError):
            q.order_by(query(other.get_class("Book")).pages.asc())

    def test_order_field_can_share_the_query_method_name(self):
        with self.handle.transaction():
            book = self.handle.get_concept("Book")
            book.properties["order_by"] = self.prop("order_by", "string")
        q = query(self.handle.get_class("Book"))
        self.assertEqual(
            [instance_id(book) for book in q.order_by(q["order_by"].asc())],
            sorted(map(instance_id, (self.dune, self.emma, self.blank))),
        )

    def test_a_query_with_no_condition_lists_every_instance(self):
        self.assertEqual(self.titles(self.q), ["-", "Dune", "Emma"])
        people = query(self.handle.get_class("Person"))
        self.assertEqual(sorted(person.name for person in people), ["Frank", "Jane"])

    def test_the_objects_found_are_the_views_own(self):
        found = list(self.q.where(self.q.title == "Dune"))
        self.assertEqual(len(found), 1)
        self.assertIs(found[0], self.dune)
        self.assertIs(self.q.where(self.q.title == "Emma").first(), self.emma)
        self.assertIsNone(self.q.where(self.q.title == "Nope").first())

    def test_comparisons(self):
        q = self.q
        self.assertEqual(self.titles(q.where(q.title != "Dune")), ["-", "Emma"])
        self.assertEqual(self.titles(q.where(q.pages > 412)), ["Emma"])
        self.assertEqual(self.titles(q.where(q.pages >= 412)), ["Dune", "Emma"])
        self.assertEqual(self.titles(q.where(q.pages < 474)), ["Dune"])
        self.assertEqual(self.titles(q.where(q.pages.between(400, 420))), ["Dune"])
        self.assertEqual(
            self.titles(q.where(q.pages.between(None, None))), ["Dune", "Emma"]
        )
        self.assertEqual(self.titles(q.where(q.title.is_in(["Emma", "Zed"]))), ["Emma"])
        self.assertEqual(self.titles(q.where(q.read == True)), ["Dune"])
        self.assertEqual(self.titles(q.where(q.title.missing())), ["-"])
        self.assertEqual(self.titles(q.where(q.title.exists())), ["Dune", "Emma"])

    def test_numbers_compare_as_numbers(self):
        q = self.q
        self.assertEqual(self.titles(q.where(q.pages == 474)), ["Emma"])
        self.assertEqual(self.titles(q.where(q.pages == 412.0)), ["Dune"])

    def test_conditions_combine(self):
        q = self.q
        self.assertEqual(
            self.titles(q.where((q.title == "Dune") | (q.pages > 450))),
            ["Dune", "Emma"],
        )
        self.assertEqual(
            self.titles(q.where((q.title == "Dune") & (q.pages > 450))), []
        )
        self.assertEqual(
            self.titles(q.where(~(q.title == "Dune") & q.title.exists())), ["Emma"]
        )
        narrowed = q.where(q.tags.contains("classic")).where(q.pages > 450)
        self.assertEqual(self.titles(narrowed), ["Emma"])

    def test_lists_and_maps(self):
        q = self.q
        self.assertEqual(
            self.titles(q.where(q.tags.contains("classic"))), ["Dune", "Emma"]
        )
        self.assertEqual(self.titles(q.where(q.tags[1] == "classic")), ["Dune"])
        self.assertEqual(self.titles(q.where(q.tags.has_key(1))), ["Dune"])
        self.assertEqual(self.titles(q.where(q.tags.exists())), ["Dune", "Emma"])
        self.assertEqual(self.titles(q.where(q.tags.missing())), ["-"])
        self.assertEqual(self.titles(q.where(q.ratings["amy"] >= 4)), ["Dune"])
        self.assertEqual(self.titles(q.where(q.ratings.has_key("amy"))), ["Dune"])

    def test_map_order_survives_flush_preserving_tags_and_terminal_moves(self):
        keys = tuple(map(QueryKey, ("z", True, 1, 1.0, "a")))
        with self.handle.transaction():
            self.dune.ratings = KeyMap(zip(keys, range(len(keys))))
        identity = instance_id(self.dune)
        previous = self.handle.get_version()
        raw = self.backend.reading(identity, "ratings", entries=True)
        ordered = self.backend.reading(identity, "ratings", entries=True, entry_order="insertion", cached=raw)
        self.assertEqual(tuple(key for key, _ in raw.entries), tuple(sorted(keys)))
        self.assertEqual(tuple(key for key, _ in ordered.entries), keys)
        with self.handle.transaction() as attempt:
            item = self.dune.ratings[keys[-1]]
            del self.dune.ratings[keys[-1]]
            self.dune.ratings[keys[-1]] = item
            attempt._flush()
            retained = self.backend.snapshot()
        self.assertNotEqual(self.handle.get_version(), previous)
        self.assertEqual(tuple(self.dune.ratings), keys)
        self.assertEqual(tuple(ObjectHandle(retained).get(identity).ratings), keys)

    def test_references(self):
        q = self.q
        self.assertEqual(self.titles(q.where(q.author == self.frank)), ["Dune"])
        self.assertEqual(self.titles(q.where(q.author != self.frank)), ["-", "Emma"])
        self.assertEqual(self.titles(q.where(q.editors.contains(self.frank))), ["Emma"])
        self.assertEqual(
            self.titles(q.where(q.author.is_in([self.frank, self.jane]))),
            ["Dune", "Emma"],
        )

    def test_a_bigint_property_holds_and_finds_any_int(self):
        self.assertEqual(self.dune.serial, 2**100)
        q = self.q
        self.assertEqual(self.titles(q.where(q.serial == 2**100)), ["Dune"])
        self.assertEqual(self.titles(q.where(q.serial > 2**99)), ["Dune"])
        with self.handle.transaction():
            self.emma.serial = -(7**90)
        self.assertEqual(self.handle.get(instance_id(self.emma)).serial, -(7**90))
        self.assertEqual(self.titles(q.where(q.serial < 0)), ["Emma"])
        with self.assertRaises(TypeError):
            _ = q.serial == 1.5
        with self.assertRaises(TypeError):
            _ = q.pages == 2**70

    def test_a_map_key_can_be_an_int_of_any_size(self):
        with self.handle.transaction():
            self.emma.ratings = {2**80: 3, -(2**70): 4, "amy": 2}
        self.assertEqual(
            self.handle.get(instance_id(self.emma)).ratings,
            {2**80: 3, -(2**70): 4, "amy": 2},
        )
        q = self.q
        self.assertEqual(self.titles(q.where(q.ratings[2**80] == 3)), ["Emma"])
        self.assertEqual(self.titles(q.where(q.ratings.has_key(-(2**70)))), ["Emma"])
        with self.handle.transaction():
            del self.emma.ratings[2**80]
        self.assertEqual(self.titles(q.where(q.ratings.has_key(2**80))), [])

    def test_a_python_name_is_used_for_the_term(self):
        q = self.q
        self.assertEqual(self.titles(q.where(q.isbn == "978-0441013593")), ["Dune"])

    def test_each_run_reads_the_view_as_it_is_then(self):
        dune_or_dark = self.q.where(self.q.title.is_in(["Dune", "Dark"]))
        self.assertEqual(self.titles(dune_or_dark), ["Dune"])
        with self.handle.transaction():
            self.blank.title = "Dark"
        self.assertEqual(self.titles(dune_or_dark), ["Dark", "Dune"])

    def test_a_query_in_a_transaction_sees_its_edits(self):
        q = self.q
        with self.handle.transaction():
            self.emma.title = "Emma Woodhouse"
            self.emma.tags.append("romance")
            self.assertEqual(
                self.titles(q.where(q.title == "Emma Woodhouse")), ["Emma Woodhouse"]
            )
            self.assertEqual(
                self.titles(q.where(q.tags.contains("romance"))), ["Emma Woodhouse"]
            )
            # A later edit in the same transaction is still committed.
            self.emma.title = "Emma W."
        self.assertEqual(
            self.backend.get_instance(instance_id(self.emma))
            .get_property("title")
            .value,
            "Emma W.",
        )
        self.assertEqual(self.titles(q.where(q.title == "Emma Woodhouse")), [])

    def test_a_query_in_a_failed_transaction_leaves_nothing(self):
        q = self.q
        with self.assertRaisesRegex(RuntimeError, "abort"), self.handle.transaction():
            self.emma.title = "Gone"
            self.assertEqual(self.titles(q.where(q.title == "Gone")), ["Gone"])
            raise RuntimeError("abort")
        self.assertEqual(self.titles(q.where(q.title == "Gone")), [])
        self.assertEqual(self.emma.title, "Emma")


class RefusalTest(LibraryCase):
    def assertRefused(self, build, error=TypeError):
        with self.assertRaises(error):
            build()

    def test_values_must_suit_the_property(self):
        q = self.q
        self.assertRefused(lambda: q.title == 3)
        self.assertRefused(lambda: q.pages == "412")
        self.assertRefused(lambda: q.pages == True)
        self.assertRefused(lambda: q.read == 1)
        self.assertRefused(lambda: q.title == None)
        self.assertRefused(lambda: q.author == "Frank")
        self.assertRefused(lambda: q.author == self.dune, ValueError)

    def test_operations_must_suit_the_shape(self):
        q = self.q
        self.assertRefused(lambda: q.tags == "sf")
        self.assertRefused(lambda: q.tags < "x")
        self.assertRefused(lambda: q.title.contains(b"D"))
        self.assertRefused(lambda: q.title[0])
        self.assertRefused(lambda: q.author > self.frank)
        self.assertRefused(lambda: q.tags["first"])
        self.assertRefused(lambda: q.tags[0][0])

    def test_python_boolean_syntax_is_refused(self):
        q = self.q
        self.assertRefused(lambda: (q.title == "a") and (q.pages == 1))
        self.assertRefused(lambda: not (q.title == "a"))  # noqa: SIM201 -- intentional Python boolean syntax refusal
        self.assertRefused(lambda: 400 < q.pages < 500)
        self.assertRefused(lambda: "sf" in q.tags)
        self.assertRefused(lambda: q.title == "Dune" & q.pages == 412)
        self.assertRefused(lambda: q.title & q.pages)

    def test_unknown_properties_raise_attribute_error(self):
        self.assertRefused(lambda: self.q.publisher, AttributeError)
        self.assertRefused(lambda: self.q.where("title == 'Dune'"))

    def test_a_condition_belongs_to_its_class(self):
        people = query(self.handle.get_class("Person"))
        self.assertRefused(lambda: self.q.where(people.name == "Frank"), ValueError)
        self.assertRefused(
            lambda: (self.q.title == "Dune") & (people.name == "Frank"), ValueError
        )
        # Two queries of one class share terms.
        other = query(self.Book)
        self.assertEqual(self.titles(other.where(self.q.title == "Dune")), ["Dune"])

    def test_query_takes_a_generated_class(self):
        self.assertRefused(lambda: query(int))
        self.assertRefused(lambda: query(self.dune))


class ViewTest(LibraryCase):
    def test_classes_belong_to_one_view(self):
        earlier = self.handle.at(self.handle.get_version())
        self.assertIsNot(earlier.get_class("Book"), self.Book)
        self.assertIsNot(type(earlier.get(instance_id(self.dune))), type(self.dune))
        child = self.handle.create_handle(HandleEnum.OVERLAY)
        self.assertIsNot(child.get_class("Book"), self.Book)
        # Within one view a data commit keeps the class.
        with self.handle.transaction():
            self.dune.pages = 500
        self.assertIs(self.handle.get_class("Book"), self.Book)

    def test_a_query_runs_in_its_classs_view(self):
        child = self.handle.create_handle(HandleEnum.COW)
        earlier = self.handle.at(self.handle.get_version())
        with self.handle.transaction():
            self.blank.title = "Dark"
        live = self.q.where(self.q.title == "Dark")
        self.assertEqual(self.titles(live), ["Dark"])
        for view in (child, earlier):
            q = query(view.get_class("Book"))
            self.assertEqual(self.titles(q.where(q.title == "Dark")), [])

    def test_mixed_links_keep_exact_object_views_and_merge_to_named_parent(self):
        root = self.handle
        frozen = root.create_handle(HandleEnum.COW)
        root_id = root.get_version().layers[0].handle_uuid
        frozen_id = frozen.get_version().layers[0].handle_uuid
        before = root.get_version()
        with root.transaction():
            self.dune.pages = 701
        child = frozen.create_handle(links=((frozen, HandleEnum.COW), (root, HandleEnum.OVERLAY)))
        self.assertEqual(child.get_parent_ids(), (frozen_id, root_id))
        self.assertEqual(child.ancestor(path=[frozen_id, root_id]).get_version(), before)
        with self.assertRaisesRegex(NotThere, "ambiguous_branch"):
            child.ancestor(root_id)
        self.assertEqual({b.path for b in child.branches()},
                         {(), (frozen_id,), (frozen_id, root_id), (root_id,)})
        with self.assertRaisesRegex(NotAcceptable, "merge_parent_required"):
            child.merge()
        book = instance_id(self.dune)
        with child.transaction():
            child.get(book).pages = 702
        child.merge_to_parent({PropertyKey(book, "pages", None)}, parent=root)
        self.assertEqual(root.get(book).pages, 702)
        self.assertNotEqual(frozen.get(book).pages, 702)

    def test_a_reference_from_another_view_is_refused(self):
        child = self.handle.create_handle(HandleEnum.OVERLAY)
        frank_there = child.get(instance_id(self.frank))
        with self.assertRaises(ValueError):
            self.q.where(self.q.author == frank_there)


if __name__ == "__main__":
    unittest.main()
