"""Folder regression cases adapted from the MacBook prop8 probe."""

import unittest

from gyldan import ObjectHandle, folders, instance_id, query
from gyldan_core import HandleEnum, QueryKey
from gyldan_testing import MemoryStorage


class FolderCase(unittest.TestCase):
    """The folder concepts, a Book concept that can go in folders, a Person
    concept that cannot, and two folders with a book."""

    def setUp(self):
        self.store = MemoryStorage()
        self.addCleanup(self.store.close)
        self.backend = self.store.get_handle("main")
        self.handle = ObjectHandle(self.backend)
        self.FolderEntry, self.Folder = folders.install_folders(self.handle)
        with self.handle.transaction():
            book = self.handle.create("concept", name="Book")
            folders.allow_in_folders(book)
            book.properties["pages"] = self.handle.create(
                "property",
                name="pages",
                property_type="number",
                required=False,
            )
            self.handle.create("concept", name="Person")
        with self.handle.transaction():
            self.shelf = self.handle.create("Folder", name="Shelf")
            self.study = self.handle.create("Folder", name="Study")
            self.dune = self.handle.create("Book", name="Dune", pages=412)
            folders.add(self.shelf, self.dune)
        self.filled = self.handle.get_version()

    def names(self, objects):
        return sorted(obj.name for obj in objects)


class SchemaTest(FolderCase):
    def test_folder_and_book_inherit_from_folder_entry(self):
        concept = lambda name: self.backend.get_concept(name)
        entry_id = concept("FolderEntry").get_instance_id()
        self.assertTrue(
            self.backend.concept_is_a(concept("Folder").get_instance_id(), entry_id)
        )
        self.assertTrue(
            self.backend.concept_is_a(concept("Book").get_instance_id(), entry_id)
        )
        self.assertFalse(
            self.backend.concept_is_a(concept("Person").get_instance_id(), entry_id)
        )

    def test_inherited_properties_are_attributes(self):
        self.assertEqual(self.dune.name, "Dune")
        self.assertEqual(self.dune.pages, 412)
        self.assertEqual(self.shelf.name, "Shelf")
        self.assertEqual(
            sorted(self.backend.get_concept("Book").get_property_definitions()),
            ["name", "pages"],
        )
        self.assertEqual(
            sorted(self.backend.get_concept("Book").get_own_property_definitions()),
            ["pages"],
        )

    def test_installing_twice_returns_the_same_classes(self):
        self.assertEqual(
            folders.install_folders(self.handle), (self.FolderEntry, self.Folder)
        )

    def test_the_store_holds_entries_by_uuid(self):
        stored = self.backend.get_instance(instance_id(self.shelf))
        dune_id = instance_id(self.dune)
        self.assertEqual(stored.get_property_keys("entries"), (QueryKey(dune_id),))
        self.assertEqual(stored.get_keyed_property("entries", dune_id).value, dune_id)


class MembershipTest(FolderCase):
    def test_add_and_read_entries(self):
        self.assertEqual(self.names(folders.entries(self.shelf)), ["Dune"])
        self.assertTrue(folders.contains(self.shelf, self.dune))
        self.assertFalse(folders.contains(self.study, self.dune))
        self.assertIs(folders.entries(self.shelf)[0], self.dune)

    def test_an_entry_can_be_in_several_folders(self):
        with self.handle.transaction():
            folders.add(self.study, self.dune)
        self.assertEqual(self.names(folders.folders_of(self.dune)), ["Shelf", "Study"])

    def test_a_folder_can_hold_folders(self):
        with self.handle.transaction():
            folders.add(self.study, self.shelf)
        self.assertEqual(self.names(folders.entries(self.study)), ["Shelf"])
        self.assertEqual(self.names(folders.walk(self.study)), ["Dune", "Shelf"])

    def test_adding_twice_changes_nothing(self):
        before = self.handle.get_version()
        with self.handle.transaction():
            folders.add(self.shelf, self.dune)
        self.assertEqual(self.handle.get_version(), before)
        self.assertEqual(len(folders.entries(self.shelf)), 1)

    def test_removing_takes_the_entry_out_of_one_folder(self):
        with self.handle.transaction():
            folders.add(self.study, self.dune)
        with self.handle.transaction():
            folders.remove(self.shelf, self.dune)
        self.assertEqual(folders.entries(self.shelf), ())
        self.assertEqual(self.names(folders.folders_of(self.dune)), ["Study"])
        self.assertEqual(self.handle.get(instance_id(self.dune)).name, "Dune")
        with self.assertRaises(KeyError), self.handle.transaction():
            folders.remove(self.shelf, self.dune)

    def test_a_cycle_is_allowed_and_walked_once(self):
        with self.handle.transaction():
            folders.add(self.shelf, self.study)
            folders.add(self.study, self.shelf)
        self.assertEqual(self.names(folders.walk(self.shelf)), ["Dune", "Study"])

    def test_history_shows_a_folder_as_it_was(self):
        with self.handle.transaction():
            folders.remove(self.shelf, self.dune)
        earlier = self.handle.at(self.filled)
        shelf_then = earlier.get(instance_id(self.shelf))
        self.assertEqual(self.names(folders.entries(shelf_then)), ["Dune"])
        self.assertEqual(folders.entries(self.shelf), ())

    def test_a_child_layer_holds_its_own_changes_until_merged(self):
        child_backend = self.backend.create_handle(HandleEnum.OVERLAY)
        child = ObjectHandle(child_backend)
        with child.transaction():
            novel = child.create("Book", name="Novel")
            folders.add(child.get(instance_id(self.shelf)), novel)
        self.assertEqual(
            self.names(folders.entries(child.get(instance_id(self.shelf)))),
            ["Dune", "Novel"],
        )
        self.assertEqual(self.names(folders.entries(self.shelf)), ["Dune"])
        child_backend.merge()
        self.assertEqual(
            self.names(folders.entries(self.handle.get(instance_id(self.shelf)))),
            ["Dune", "Novel"],
        )


class RefusalTest(FolderCase):
    def test_only_a_folder_entry_can_be_added(self):
        with self.handle.transaction():
            person = self.handle.create("Person")
            with self.assertRaises(TypeError):
                folders.add(self.shelf, person)

    def test_only_a_folder_holds_entries(self):
        with self.handle.transaction(), self.assertRaises(TypeError):
            folders.add(self.dune, self.shelf)
        with self.assertRaises(TypeError):
            folders.entries(self.dune)

    def test_an_entry_from_another_view_is_refused(self):
        earlier = self.handle.at(self.filled)
        with self.handle.transaction(), self.assertRaises(ValueError):
            folders.add(self.study, earlier.get(instance_id(self.dune)))

    def test_adding_needs_a_transaction(self):
        with self.assertRaises(RuntimeError):
            folders.add(self.study, self.dune)


class QueryTest(FolderCase):
    def test_a_query_on_folder_entry_finds_every_kind_of_entry(self):
        everything = query(self.FolderEntry)
        self.assertEqual(self.names(everything), ["Dune", "Shelf", "Study"])
        self.assertEqual(
            self.names(everything.where(everything.name == "Dune")), ["Dune"]
        )
        found = everything.where(everything.name == "Shelf").first()
        self.assertIs(found, self.shelf)
        self.assertIs(type(found), self.Folder)

    def test_folders_that_hold_an_entry_are_a_query(self):
        q = query(self.Folder)
        self.assertEqual(self.names(q.where(q.entries.contains(self.dune))), ["Shelf"])
        self.assertEqual(self.names(q.where(q.entries.missing())), ["Study"])


if __name__ == "__main__":
    unittest.main()
