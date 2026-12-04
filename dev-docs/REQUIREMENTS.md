# gyldan-python: requirements

Status: 16 November 2026. Requirements, with proposed interfaces. A signature
marked *proposed* is a starting point, not a decision.

## Purpose

gyldan-python is gyldan for Python programs. It has two parts:

- **the native module**, which implements the interface of
  [gyldan-core-py](../../gyldan-core-py/dev-docs/REQUIREMENTS.md) over the C++
  databases, both the one in memory and the one on shared files;
- **the object layer**, which lets a program work with instances as Python
  objects of generated classes, with queries, folders and migrations.

## Where it sits

- **Uses:** gyldan-core-py; [gyldan-core](../../gyldan-core/dev-docs/REQUIREMENTS.md),
  [gyldan-memory](../../gyldan-memory/dev-docs/REQUIREMENTS.md) and
  [gyldan-shared](../../gyldan-shared/dev-docs/REQUIREMENTS.md); and, from
  outside gyldan, `pybind11` and the released `yidl` package.
- **Its tests also use:**
  [gyldan-test-py](../../gyldan-test-py/dev-docs/REQUIREMENTS.md).
- **Used by:** programs. See
  [the repository map](../../dev-docs/repo-map.md).
- **Rules for the code:**
  [C++ coding standards](../../dev-docs/CPP_CODING_STANDARDS.md) for the
  native module. Python 3.12 or later.

## Requirements

### The native module

- **PY-1.** It implements every abstract class of gyldan-core-py and passes
  that repository's conformance suite, on a database in memory and on a
  database in a folder. A case of the suite that uses a call gyldan-core-py
  has yet to add is passed once that call is added (see Deferred).
- **PY-2.** It is written against the abstract interface of gyldan-core, and
  against the calls gyldan-memory and gyldan-shared offer to make and open a
  database. It reaches into nothing beneath them: no segment, no journal
  file, no lock, and no call of the operating-system layer. It gives
  gyldan-shared a folder as its path. The system's error number of a failure
  (PY-18) and the boot identity a test sets (PY-57) are taken as
  gyldan-shared gives them.
- **PY-100.** Neither the native module nor the object layer makes, encodes
  or decodes a record of the journal. Records are gyldan-core's, and only the
  C++ databases use them.
- **PY-3.** It adds no meaning of its own. Each Python call is one call, or a
  fixed few, of gyldan-core: the calls gyldan-core-py gives for it in its
  table (PYC-3), and beyond them only the reads its checks need. The calls
  this module adds to that interface are given the same way, in the table
  under Interface.
- **PY-4.** A database is made in memory, created in a folder, or opened from
  a folder, to read and write or to read only. A folder that holds several
  databases is opened by naming one through its root-handle journal's
  filename or stem. With no selector, exactly one logical database is opened;
  none or several is a named refusal, never a first-found choice. The stem
  is the database's symbolic name. Creation passes that name to gyldan-shared
  and listing returns names, root-journal filenames and database UUIDs.
  Related files use the same stem with distinguishing suffixes under the
  catalogue's convention; the wrapper does not derive membership from names
  or construct those filenames itself. Headers remain authoritative.
  Every folder open, including an explicitly selected database, uses
  gyldan-shared's scan of all files for the header catalogue and file
  UUID-to-handle/unit inventory (PYC-11). This is not journal replay or a
  full file-body audit, and opening cost may grow with directory size.
- **PY-5.** Opening says what it did, in the four terms of gyldan-shared
  (SHR-46): opened as found, brought up to date, rebuilt, or opened as last
  published. For available, non-rebuilding state, the last is what an open
  to read only gives, and an open to read and write that did not take the
  writer's lock. It is said for the
  root's unit when the storage is opened, and for a child's unit once a call
  through a handle of it has opened that unit. A storage in memory says
  opened as found.
  While a unit is being rebuilt, its affected current state is unavailable
  for normal reads and new transactions until the rebuild completes and
  its final handle-local change number is known and published. The provider
  refuses unavailable operations with `DatabaseRefused`, proposed reason
  `rebuilding` (PYC-41). Read-only availability checks take no locks, and
  healthy writable opens exclude rebuild. A fresh open can be refused and
  retried later; it never returns a usable handle onto half-built state.
  A read already holding a complete immutable view may finish that view.
  Retained stale views under PY-107 remain readable as their captured state.
- **PY-6.** Every error of gyldan-core, gyldan-memory and gyldan-shared
  reaches Python as a class with a named reason. An error of gyldan-core is
  raised as one of the first five of gyldan-core-py's six classes (PYC-29):
  not there, not acceptable, not allowed in the present state, writer busy,
  and commit outcome unknown. The sixth is database refused (PY-104). No
  error reaches Python as a bare runtime error.
  An uncertain-commit error preserves the handle UUID and transaction UUID
  of the attempt, as required by PYC-29 and PYC-37.
- **PY-104.** A database that gyldan-shared refuses to make or open as asked
  is raised as the `DatabaseRefused` of gyldan-core-py (PYC-29), with
  gyldan-shared's named reason and, where it gives them, the file and the
  place in a journal that the refusal is about. This module defines no
  class of its own for it. The same translation applies when a later read
  or transaction start is refused because its current state is being
  rebuilt; the proposed reason remains `rebuilding` (PY-5).
- **PY-7.** Turning a C++ error into a Python one is registered so that it
  costs the same whatever other native modules the program has loaded.
- **PY-8.** A read of a value that is not there goes through a call that
  raises nothing on either side.
- **PY-9.** A storage can be closed and opened again. Using a closed storage
  or a handle of one is refused by name. Stale state after commit I/O failure
  is distinct from explicit close (PY-107).
- **PY-10.** A storage opened before a `fork` is unusable in the child,
  whether its database is in memory or in a folder. Every call there that
  reads or changes the database through it, through a handle of it or through
  an object of it is refused by name, and so is `reopen`. The child opens a
  storage of its own. This is what gyldan-shared and gyldan-memory state of
  their storages; they tell a child from its parent by the value
  gyldan-files supplies for that (FILES-53), and the native module adds no
  test of its own. Their two refusals, each named forked, reach Python as
  one class with the reason `forked`.
- **PY-11.** Calls that may wait, such as a commit on files, release the
  interpreter's lock while they wait.
- **PY-13.** The native module is built and tested on macOS, Linux and
  Windows.
- **PY-14.** Its tests are written for `pytest`.
- **PY-15.** It is installed as `gyldan-python` and imported as `gyldan`,
  an ordinary package. The object layer, queries, folders and migrations are
  its modules `gyldan.objects`, `gyldan.query`, `gyldan.folders` and
  `gyldan.migrations`.
- **PY-12.** Values cross the boundary without loss: a Python `int` of any
  size, a float, text, a boolean, `None` and a reference, each with its
  property type. Keys cross the same way, in the Python forms gyldan-core-py
  gives (PYC-16): `None` for no key, an `int` of any size, a `str`, a `bool`
  and a `float`. A position and an integer key are one kind of key, a Python
  `int` (CORE-56 of gyldan-core). Keys of different kinds are different
  keys, also where Python treats them as equal: `1`, `1.0`, `True` and `"1"`
  are four. Any other Python value given as a key is refused as not
  acceptable.

### The native module: values and calls

- **PY-16.** A read that falls back on a property's default, or refuses
  because a required property has no value, takes the value and its
  definition from one call and one state of the database (CORE-7 of
  gyldan-core). A writer that commits meanwhile changes neither.
- **PY-53.** `define_property` makes a property definition and attaches it to
  the concept under its name. When the concept itself already has a
  definition under that name it revises that one instead: the definition
  keeps its identity and the same id is returned (PYC-21 of gyldan-core-py).
  In revising it removes the old default first, so that the type can change,
  and then writes the new default if one is given. It refuses as not
  acceptable, before anything is written, a name that is not text or is
  empty, a type that is not a property type, a `required` that is not a
  boolean, and a default whose type is not the property's.
- **PY-54.** `use_property` attaches an existing property definition to the
  concept under the definition's own name (PYC-22). It refuses as not
  acceptable an instance that is not a property definition, and a definition
  that lacks a name, a type or `required`.
- **PY-55.** A builder makes one instance, with the name and the values it
  was given, when `build` is called, and needs an open transaction. The
  instance and its values reach the store in one call (CORE-91 of
  gyldan-core), so that if the name or any value is refused nothing of the
  instance is left in the transaction (PYC-23). A second `build`, and a
  value given after building, are refused as not allowed.
- **PY-56.** `get_property` of a property that has no value follows PYC-14.
  It refuses as not acceptable when the instance's concept does not have the
  property, and when the property is required, even if it also has a
  default. Otherwise it gives the default when the definition has one, and
  refuses as not there when it has none. A read of one entry by its key
  applies none of this: the entry is there or it is not (PYC-15).
- **PY-60.** An instance id that is not the text of a UUID names an instance
  that is not there. A change number that is negative, or later than the
  change the handle reads at in its own layer, names a change that is not
  there. Each is reported as not there, not as a value that is not
  acceptable.
- **PY-103.** A change number that a call gives or takes is a number of that
  handle's own layer, unless the call names the layer with it. Each handle
  numbers its own changes, as gyldan-core says, and the same number in a
  child and in its parent is unrelated. Neither the native module nor the
  object layer compares the change numbers of two handles. A view's version
  is one change number for each layer from its handle to the root, and two
  versions are the same only when every layer's number is. In the forms of
  gyldan-core-py: `get_version` gives a `Version`, `at` takes a `Version` or
  a change number of the handle's own layer, and `last_change_number` gives
  a `LayerChange`, which names the handle whose layer holds the change
  (PYC-34 to PYC-36). Direct-parent handle metadata is a separate UUID list:
  empty for a root and one parent for a first-build child, in the same
  logical database, with cycles illegal (PYC-40). A root handle may use the
  logical database UUID. This does not change the single-parent creation
  and merge APIs or authorize multiple-parent handle inheritance. A
  multiple-parent list is unsupported, never reduced to its first entry.
- **PY-61.** An integer that does not fit 64 bits, given with the type
  `number`, is refused as not acceptable, and the error names `bigint`. It is
  never wrapped and never silently stored as a `bigint`.
- **PY-62.** An argument of the wrong form is refused as not acceptable before
  anything is read or written: a handle mode that is not one of the two, a
  value that is not a `PropertyValue` with a `PropertyType`, a condition tree
  that is malformed, and the like.
- **PY-63.** Asking a storage for its root handle again gives the same Python
  handle object. Which names a storage answers to is gyldan-core's rule
  (CORE-24).
- **PY-64.** Two instance objects are equal when they are the same instance
  seen through the same handle, and equal ones hash alike. An instance object
  and a handle each have a readable `repr`.

### The native module: paths, closing and forks

- **PY-17.** A folder given as a relative path is resolved against the working
  directory when it is given. The storage, its reopening and `folder()` are
  unaffected by a later change of working directory.
- **PY-58.** An empty text path is refused as an operating-system error
  (PY-18) and nothing is created. An empty `pathlib.Path` is the working
  directory, as Python makes it.
- **PY-59.** A path that is not valid UTF-8, as `os.fsencode` gives it,
  reaches the database unchanged. An error that names such a path is raised
  as its own class with the path in its message, never as a decoding error.
- **PY-18.** A failure of the operating system, such as a folder or a file
  that cannot be read, written or mapped, reaches Python as `OSError` with
  the system's error number, so that Python gives `PermissionError` and the
  like. It is never reported as a database that is missing or refused.
- **PY-65.** The segment size can be given wherever a storage that may make
  segments is made or opened: in memory, created in a folder, or opened to
  read and write. A size that is not allowed is refused as not acceptable. A
  storage opened to read only makes no segment, and a size given to it means
  nothing.
- **PY-19.** Closing a storage releases every handle made from it, children
  and handles fixed at a change included. A transaction open on any of them
  is abandoned, nothing of it is kept, and the writer's lock it held is given
  up. Closing again does nothing.
- **PY-50.** After reopening, a storage is open as it was first opened, to
  read and write or to read only, and reads what was committed before it was
  closed. Handles obtained before the close stay refused: the caller asks for
  new ones, and the root handle keeps its name. A storage in memory keeps
  its database while it is closed, as the value gyldan-memory gives for one
  (MEM-11), and reopening opens a new storage over that same database. A
  storage in a folder opens the folder's database again.
  A storage instance made stale by commit I/O failure cannot be reopened;
  a caller creates a fresh storage by `open` at the same location (PY-107).
- **PY-51.** A storage closed by Python code that a call runs while it
  converts its arguments makes that call refuse by name, as PY-9 says. No
  call uses a handle after its storage has been closed.
- **PY-52.** In a child made by `fork`, letting go of a storage opened before
  the fork, by closing it, by discarding it or by the child's exit, writes
  nothing at all: no change to any file of the parent's and no abort record
  in a journal. It releases no lock of the parent's, and the child holds
  none of them. The parent's storage, and a transaction open on it at the
  fork, go on working. gyldan-shared and gyldan-memory state this of their
  storages; the native module runs no rollback and no close of its own in
  the child that would undo it.
- **PY-105.** One process can have several storages open at once: databases
  in memory, databases in folders, and more than one storage of one folder's
  database. Each is used on its own. Two storages of one database take turns
  as writers exactly as two processes do, and each reads what the other
  commits.
- **PY-68.** Calls made from several threads at once never corrupt a database
  and never crash the interpreter, also while a call has released the
  interpreter's lock (PY-11). Which calls may be made at once is open
  decision 8.

### The native module: tests

- **PY-57.** For its tests the native module lets a Python test set the boot
  identity the database sees, through the boot source that gyldan-shared's
  calls that take a path accept from a test (SHR-7, SHR-9). gyldan-shared
  tells a test's `Watch` of each named point of a commit and of a rebuild
  (SHR-9), and the module passes those calls on to a Python test, so that
  the test can stop or kill a process exactly there. It adds no point of its
  own and reaches beneath nothing (PY-2). These calls are no part of the
  interface a program uses.
- **PY-66.** For a test the native module can be given the source of its ids,
  for a database in memory (MEM-8 of gyldan-memory). Given the same source
  and the same calls it gives the same ids as gyldan-test-py (TPY-8), so
  that the two are compared result by result.
- **PY-67.** A test that depends on random timing takes it from a seed that is
  fixed, can be set, and is reported with every failure. Every wait on
  another process is bounded.

### The object layer

- **PY-20.** It is written against gyldan-core-py and nothing below it. It
  runs unchanged on the native module and on gyldan-test-py. It needs the
  calls gyldan-core-py lists as additions to its interface, and holds in
  full once they are added (see Deferred).
- **PY-21.** For a concept it gives a Python class, generated from the
  concept's definition as a handle sees it. An instance of the concept is an
  object of that class; its properties are attributes.
- **PY-22.** The classes are generated with the released `yidl` package.
  Class source is produced by `yidl` templates, not by joining text in
  Python.
- **PY-23.** A class is generated once for a definition and kept. Reading an
  attribute does not read the concept's definitions again; what a class knows
  of its definition is valid for the version it was generated at (PY-103).
- **PY-24.** Reading an attribute that holds a single value costs at most one
  read of the store. When a default has to be found, the value and the
  default come from that one read and from one state of the database
  (PY-16), whatever another writer commits meanwhile.
- **PY-97.** The object layer caches property values; the store does not. An
  object keeps the committed value of each property it has read, and keeps
  "no value" as it keeps a value. While the object's view is unchanged,
  reading the attribute again reads no value from the store: always on a
  handle fixed at a change, and on any other handle with no transaction open
  for as long as its version is the same (PY-103). A kept value is never
  returned once the store would give another for the object's view.
- **PY-25.** A concept that extends another gives a class that extends the
  other's class. A property a concept inherits is an attribute of its class
  like one of its own.
- **PY-26.** A concept can be made by writing a Python class, and the two
  stay in step.
- **PY-27.** A query is written against a generated class. The query has a
  term for each property of the class, named as the class names it.
- **PY-37.** A condition is built from terms: with `==`, `!=`, `<`, `<=`, `>`
  and `>=`; with named tests for a range, one of several values, having a
  value, having none, and containing a text or bytes substring. A property
  with many entries supports entry equality, key presence and entry selection
  by key. Conditions combine with `&`, `|` and `~`.
- **PY-38.** Every mistake is raised while the condition is built, before
  anything is read: a property the class does not have; a value of the wrong
  type; a range on a reference; a condition from another class or another
  view; and the mistakes of PY-42 to PY-44.
- **PY-39.** A query runs when it is iterated, and yields objects of the
  class. Each run answers as of the view's version when it starts. `first()`
  gives one matching object or `None`.
- **PY-40.** A query run inside a transaction sees what the transaction's
  objects show: their unwritten edits are written to the store's transaction
  before the query runs. The objects keep those edits: a later edit in the
  same transaction is committed with the rest, and a transaction that fails
  leaves nothing of what the query saw.
- **PY-41.** The condition reaches the store as a condition tree and the
  store evaluates it. The object layer filters and sorts nothing itself.
  A query with no condition is the store's listing of the concept's
  instances. Query and listing support, the condition representation and
  their result support are required now in the C++ provider and core-py
  interface (PYC-42); they are not deferred additions. Each result supplies its
  instance UUID, actual concept UUID, captured query view and the schema/class
  metadata needed for the native wrapper to return a `ConceptInstance`
  bound to the requesting handle
  and for the object layer to construct its generated object without
  follow-up identification or schema reads. The provider may share and
  deduplicate a finite recursive schema graph across results. This does not
  eagerly load every ordinary property value (CORE-19). Exact new interface
  spellings remain proposed.
- **PY-42.** A term and a condition have no truth value and cannot be tested
  with `in`. Python's `and`, `or`, `not`, `in` and a chained comparison such
  as `0 < t < 5`, each of which would silently drop part of a condition, are
  refused while the condition is built. So are `&`, `|` and `~` applied to a
  term, which is what leaving out the parentheses round a comparison does.
- **PY-43.** Building a condition also refuses `None` as a value, and the
  error points to the tests for having a value and having none. For a
  reference it refuses anything that is not an object of a class of the
  query's own handle, an object of another handle, and an object of a concept
  that the property's target concept does not allow. `where` refuses anything
  that is not a condition. `query` refuses a class that no object handle
  made, a subclass of one included.
- **PY-44.** Each comparison and named test applies to stated shapes and types
  only, listed under Interface. Using one on a property of another shape, or
  with a value of another kind, is refused while the condition is built. A
  value suits its property as an assignment would, with these limits: a
  boolean is not a number; an integer that does not fit 64 bits is not given
  for a `number`; a float is not given for a `bigint`; an entry of a list is
  named by an integer position; and a key of a map is text, an integer, a
  float or a boolean.
- **PY-45.** `!=` is exactly the negation of `==`, and so holds for an
  instance with no value. The test for having no value is exactly the
  negation of the test for having one, which for a property with many
  entries holds when it has any entry. `between` includes both of its bounds,
  either of which may be left out, and no range holds for a property with no
  value. Numbers compare by value, exactly, across integers, floats and
  integers of any size, as gyldan-query says for a condition (QRY-10): 5
  equals 5.0. A
  reference compares by the instance it names. Every test looks at the
  stored value only, whatever default the property's definition has (CORE-8
  of gyldan-core and QRY-11 of gyldan-query): `==` does not hold for an instance that has
  no value, even when the default is the value compared.
- **PY-46.** A query on a class yields the instances of its concept and of
  every concept that extends it (CORE-40 of gyldan-core), each as an object
  of the class of its own concept. Actual concept identity and the needed
  class metadata come from the query/list result (PY-41), including on a
  cold cache; wrapping makes no further identification or schema read.
  Matching membership and result metadata stay captured, but objects come
  from the original ObjectHandle's canonical registry (PY-79), with its
  own classes (PY-80). They are not replaced by per-query objects or rebound
  to a new handle, and later attribute reads follow that owning handle's
  existing rules. Inside a transaction, class-construction metadata uses
  the starting committed schema (PY-98), with an explicit schema view or
  stamp distinct from the query view containing staged values. Object
  materialization from an uncommitted concept definition is refused as in
  PY-86. The definition-change rule of PY-81 is unchanged.
- **PY-96.** A query yields its objects in the order the store gives the
  instances. The object layer sorts nothing.
- **PY-28.** Folders are ordinary concepts supplied here: an instance can be
  put in a folder, taken out, and listed, and folders can hold folders.
- **PY-47.** A folder holds its entries by their ids and does not own them:
  putting an instance in a folder changes nothing about the instance. An
  instance can be in several folders at once, and at most once in each; every
  folder that holds it can be listed. Taking an entry out of a folder leaves
  the instance, and its place in other folders, as they were. Walking from a
  folder gives each reachable entry once, also when folders hold one another
  in a cycle. A folder's contents follow history and child handles like any
  property.
- **PY-48.** Only an instance whose concept extends the folder-entry concept
  can be put in a folder, and a concept is allowed in folders by making it
  extend that concept. Putting in any other instance, or an object of another
  handle than the folder's, is refused by name, and so is using as a folder
  something that is not one. Adding an entry already there changes nothing.
  Taking out an entry that is not there is refused by name. Adding, taking
  out and allowing each need an open transaction.
- **PY-49.** Installing folders makes the folder and folder-entry concepts
  when the handle sees neither, and gives their two classes. When both are
  there it makes nothing and gives the same classes. A handle that sees only
  one of the two is refused by name.

### Objects and their classes

- **PY-72.** A concept and a property definition are themselves objects of
  generated classes: the built-in concepts `concept` and `property` have
  classes like any other. A concept is created like any other object and
  needs a name. Its properties are a map, by property name, of property
  objects that can be added to, changed and deleted, and the concepts it
  extends are a map of concept objects. A committed change to either changes
  the class generated for the concept (PY-81).
- **PY-73.** A property definition may carry a Python name, used as the
  attribute name in place of the property's own name; a shape, which says
  whether the attribute is a single value, a list, a map or a reference; and
  a target concept, which a reference must be an instance of. A concept may
  carry a Python name, used as its class name. With no shape, a property
  whose type is a reference is a reference and any other is a single value. A
  list or map whose type is a reference is a list or map of references. These
  are property definitions of the built-in concepts, which gyldan-core
  defines.
- **PY-79.** Within one object handle an instance has one object: looking it
  up again, finding it by a query and reaching it through a reference all
  give the same object, until its concept's definition changes. For an
  affected record, successful migration refreshes the existing live object
  with its effective generated class, field bindings and cached values.
  Retained collection views follow the current binding while its collection
  shape is compatible. Committed-only and fixed values follow their own
  captured schemas.
- **PY-80.** A class given by an object handle belongs to that handle alone
  and knows it. A handle fixed at a change and a child handle give classes of
  their own, so an object of one is not an instance of the other's class.
  What is generated for one definition is generated once for a storage and
  shared by every handle of it that sees that definition.
- **PY-90.** What is generated for a concept depends only on what its
  definition says: the names, Python names, shapes, types and target concepts
  of its properties, taken in the order of their names. It is the same source
  on every run. A change that alters none of these, such as a new default or
  a commit of data, generates nothing new. A concept with no properties still
  gives a class.
- **PY-81.** A committed change to a concept's definition gives a new class,
  and new objects of it, from the next lookup on. A commit that changes only
  data keeps the class and every object of it. A definition edit not yet
  committed changes no class. A change to a concept that other concepts refer
  to does not generate their classes again: a reference finds the class of
  its target through the handle when it is read.
- **PY-98.** While a transaction is open on an object handle, the class the
  handle gives for a concept is the class of the state the transaction
  started from (CORE-15 of gyldan-core). A commit made elsewhere meanwhile,
  such as in the parent of an overlay, gives no new class, and no second
  object for an instance, until the transaction has ended.
- **PY-88.** An object from a handle fixed at an earlier change is read-only:
  assigning to it and opening a transaction on its handle are refused by
  name. It reads values as they were at that change, and its class has the
  attributes the concept's definition gave then.
- **PY-87.** Asking for the class of a concept whose definition cannot be a
  Python class is refused, before any source is produced, with an error that
  names the property and the reason. The reasons are: a concept or property
  name that has no Python name and is not an identifier in normalised form,
  is a keyword, or starts with two underscores; two properties with one
  attribute name; a name the class or a query uses itself, such as `where`
  and `first`; a shape that does not fit the property's type; and a target
  concept that is not a concept the handle sees.
- **PY-91.** A generated class has no public attribute or method other than
  its concept's properties, so a property may be named `current` or
  `instance_id`. Everything else a caller does with an object is a function
  of the module.
- **PY-92.** What is generated for a storage is kept no longer than the
  storage, and what keeps it does not keep a storage or its database alive.
- **PY-95.** An object whose storage has been closed refuses every read and
  every assignment by name (PY-9). It never reads memory that has been
  released.
- **PY-94.** Whatever is kept in the repository that was produced from the
  `yidl` templates is recorded with the hashes of its sources and the
  versions of the tools that made it. A test checks that it is exactly what
  the templates and the named `yidl` release produce.

### Transactions and attributes

- **PY-29.** An attribute is assigned only inside a transaction of the
  object's handle; outside one the assignment is refused by name. The objects
  hold their edits until the transaction ends. When the block ends normally
  every changed object is written and the store commits once, so that all of
  them are one change.
- **PY-70.** One transaction is open at a time on an object handle; a second
  is refused by name. Different handles of one database can each have a
  transaction open, as gyldan-core allows.
- **PY-71.** A transaction block gives a value that, once the block has
  committed, holds the change number of the commit, a number of the handle's
  own layer (PY-103). When the transaction changed nothing it holds the
  number the handle already had (CORE-11 of gyldan-core).
- **PY-106.** The storage exposes gyldan-core-py's per-handle transaction
  outcome lookup (PYC-37). After an uncertain commit, the caller opens a fresh
  storage at the same location and asks with the handle and transaction
  UUIDs from the error. The wrapper preserves `committed`, `not_committed`
  or `unknown` and the optional handle-local change number. It never turns
  missing or insufficient evidence into non-commit, treats reopening alone as proof of
  an outcome, or retries automatically. A retry uses a new transaction UUID;
  it can reuse a local change number only after proven non-commit and with
  no intervening numbered change consuming that number on the handle
  (PYC-38). Provider I/O errors keep their normal reporting. A successful
  no-change operation has journal outcome `not_committed` (CORE-78).
- **PY-107.** After commit I/O failure or an unknown commit outcome, existing
  API objects are retained as stale and remain readable with their local
  creations, edits and removals. Reads include previously unread properties,
  collections and references, using a retained C++ provider view plus the local changes;
  concept instances in that provider share the stale-readable contract,
  and warming the Python cache is not a prerequisite. Their values do not
  assert that the attempt committed or refresh to later state. Mutation,
  starting or completing transactions, opening another handle or fixed view,
  and reopening through the failed storage session are refused as
  `NotAllowed`, with a named stale-state reason proposed as
  `stale_after_io_failure`. A fresh
  storage opened at the same location is separate: it never restores
  writability to the old objects or silently moves them to its view. Writer
  cleanup preserves their read ownership while permitting fresh recovery.
  Explicit close still follows PY-9, PY-19 and PY-50. An arbitrary read I/O error does
  not by itself invoke this commit-failure rule.
- **PY-108.** A proven noncommitted staging append failure (CORE-149/PYC-45)
  immediately clears the failed handle's tentative object state and cached
  readings, including after a query-triggered flush whose exception is caught
  inside the block. Existing instances and retained collection views read the
  pinned transaction-start view; pending-only objects become invalid. The
  transaction retains the original `StagingIOError`, accepts no more writes,
  and reports it at block exit while ending the provider attempt. An error
  during context entry is cleaned up there because no exit callback will run.
  A new transaction reuses the same open session, handle, instances and retained
  collection views after provider-managed writer recovery. No unrelated handle
  is invalidated. This is separate from PY-107's unknown/commit I/O retention.
- **PY-89.** When a block ends with a body exception, or its commit is
  definitely refused without an I/O failure, every edit is discarded, the
  store's transaction is rolled back, and the transaction has no committed
  or published effects; the exception goes on to the caller. Pending edits
  may already have been flushed as uncommitted journal records, for example
  before a query. Those records may remain, but recovery and replay never
  apply a rolled-back transaction as committed state. The objects discard
  their edits even when the store's rollback
  itself raises, and are usable in the next transaction. Commit I/O failure
  and an unknown commit outcome instead follow PY-107: the objects retain
  their edits and become stale, with no automatic rollback or discard.
  Their eventual journal outcome is queried through PY-106.
- **PY-86.** `create` takes the concept by name or as its object, and the
  initial values by attribute name, which it writes in the order given. It
  needs an open transaction, and returns the object that a lookup of the new
  instance gives. It refuses by name: a property the class does not have; a
  concept created without a name; an object that is not a concept; a concept
  name the handle does not see; and a concept whose definition is not yet
  committed. A second concept with a name the handle already sees is refused
  as the store refuses it. An instance created in a transaction that is
  rolled back or definitely rejected does not exist in committed state.
  Its retained API object after commit I/O failure is governed by PY-107;
  reading its local values does not establish committed existence.
- **PY-82.** An attribute whose property has no value reads as the property's
  default, or as `None` when there is none. Assigning `None` removes the
  value; to a reference it stores a reference to nothing.
- **PY-83.** At commit an object writes only the properties, and only the
  entries of a list or map whose value, presence, or effective map placement
  changed. An explicit delete and reinsert survives flush even when the
  restored value and terminal position agree with the initial view. Each
  accepted flush operation advances the staged value and order together.
- **PY-84.** Whether a value differs is judged as gyldan-core judges the
  equality of values (CORE-55). Assigning the float 5.0 over the integer 5,
  or, where the property takes either, the integer 1 over the boolean true,
  is a change and is written. Map placement is a separate change test.
- **PY-85.** A value assigned to an attribute is stored with the type its
  property declares. A value that does not suit that type, or one such entry
  in a list or map, is refused by name no later than the end of the
  transaction, and nothing of that transaction is stored.
- **PY-93.** An attribute whose property is of unknown type, with a single
  value, takes text, bytes, a number or a boolean and stores each under its own
  type; an integer that does not fit 64 bits is stored as a `bigint`. The
  default of a property definition is such an attribute, and a default whose
  type is not its property's is refused.
- **PY-74.** A property with many entries is one attribute. Outside a
  transaction, and on a handle fixed at a change, a list reads as a tuple and
  a map as a read-only `KeyMap`. Inside a transaction each reads as a guarded
  mutable list/mapping view, supporting ordinary in-place edits. Retained views
  resolve through their instance after rollback and later transactions; writes
  outside an active writable transaction refuse. List positions and tagged map
  keys retain their usual meaning. A property with no entries reads as empty.
  The entries one read gives all come from one state of the database.
  Built-in and application maps traverse their effective insertion order in
  key and item reads. Starting values and whole-map assignment follow the
  input mapping's iteration order. Updating a present key keeps its position.
  A missing or reinserted key appends to the visible capture. Historical,
  committed and retained pending reads keep their captured values and order.
- **PY-75.** A list is keyed by position: its entry *i* is stored under
  position *i*. An edit made in place, with no assignment, is committed like
  any other. At commit only the entries that differ are written and each
  entry dropped is removed; no length is stored.
- **PY-99.** Map attributes follow gyldan-query's tagged key mechanism.
  Boolean, arbitrary integer, real and text keys may coexist without implicit
  conversion. `True`, `1` and `1.0` name distinct entries. `KeyMap` accepts raw
  keys for indexing and returns `QueryKey` keys on iteration, preserving kinds
  when copied to a Python dict. Colliding input kinds must arrive as tagged
  keys or a sequence of pairs: a raw Python dict has already collapsed them.
  Real negative zero is zero; NaN and the no-key sentinel are refused as map
  entry keys. No new key-kind bootstrap metadata is introduced.
  Core key traversal and raw migration keys use the canonical tagged-key order.
- **PY-76.** A reference property reads as the object of its target, found
  through the owner's handle, so that the target is seen in the owner's view.
  A reference to nothing reads as `None`. The entries of a list or map of
  references read as objects too.
- **PY-77.** An assignment to a reference is checked before it is kept: the
  target must be in the same database and, where the property names a target
  concept, be an instance of it or of a concept that extends it. Otherwise
  the assignment is refused by name. The same holds for one entry of a list
  or map of references.
- **PY-78.** `current(obj)` gives a read-only view of an object's committed
  values, which ignores edits not yet committed. It is the same view on every
  call and stays valid across commits and rollbacks. A reference read through
  it gives the target's own such view, a list or map read through it cannot
  be changed, and assignment to it is refused.

### Migrations

- **PY-30.** Prepare and assess a proposed change before opening the
  transaction that will stage it. The provider pins the committed source
  views for the assessment.
- **PY-31.** A Python converter consists of exact UTF-8 source and a
  top-level class name. The runner verifies their runtime identity, creates
  the class with no arguments, and calls `migrator(old, new)`. The method
  returns `None`. The old and new objects use separate schema-bound
  generated classes with the same instance and concept identities. The
  local resolver compiles declared Python dependencies from their verified
  source bytes. Certification of native extensions and modules loaded by
  an external loader requires a host resolver that can attest the running
  module.
- **PY-32.** *Publication gate.* The caller explicitly supplies the
  transaction when staging an eligible schema change. The provider stages
  the schema and a Migration record linking the exact definitions together.
- **PY-33.** A read of an older record follows the ordered path to the target
  schema visible in that view. A live read can enlist an implicit provider
  transaction and stage its completed conversions in that attempt.
  `ObjectHandle.in_transaction()`, `commit()` and `rollback()` use the
  provider's transaction identity. Entering `handle.transaction()` adopts
  an active implicit attempt on that endpoint.
- **PY-34.** Preflight reports proposed compatibility and conversion
  findings without creating a writer or changing any instance. The report
  carries a provider authorization token only when complete and eligible.
- **PY-35.** *Publication gate.* A direct definition extension with a
  compatible unambiguous default can preserve the existing materialization
  epoch. The provider checks the extension against the exact source bindings.
- **PY-36.** A decorated definition normalizes to a proposal with the
  existing concept identity. The proposal defaults to the name `migration`
  and validator policy `require_repair`. The deprecated `retain_existing`
  policy requires an explicit selection. The built-in runner supports
  ordinary attribute access and a separate `migration_view(record)` API
  for typed keys and values.
- **PY-101.** *Live conversion gate.* A persisted conversion is a new
  revision. Historical views retain their captured definitions and values.
- **PY-102.** A converter or assessment report callback cannot begin,
  commit, roll back or otherwise mutate a Gyldan transaction while the
  callback is active. This applies to writes through another endpoint,
  including writes through buffered generated fields and collections.
  The converter can write to its detached target. Bulk conversion will
  stage successful candidates together in the caller's transaction.

## Interface (proposed)

Module `gyldan`.

```python
class Opened(Enum):                           # PY-5; the four results of gyldan-shared
    AS_FOUND = "as_found"
    BROUGHT_UP_TO_DATE = "brought_up_to_date"
    REBUILT = "rebuilt"
    AS_PUBLISHED = "as_published"             # available, non-rebuilding state; read only, or the lock was not taken


# PY-104: the error raised is gyldan_core.DatabaseRefused. As this module raises it, it has
#     reason: str                # gyldan-shared's named reason, as text
#     file: str | None           # the id of the file it is about, if it names one
#     position: object | None    # the place in a journal, if it names one: gyldan-shared's
#                                # JournalPosition, opaque to the caller


class DatabaseProblem:                       # proposed immutable listing diagnostic
    reason: str                             # shared's named catalogue problem
    files: tuple[str, ...]                   # affected file UUIDs
    names: tuple[str, ...]                   # affected filenames

class DatabaseInfo:                          # proposed immutable listing value; PY-4
    name: str | None                        # root-handle journal's stem, if established
    root_journal: str | None                # its filename, if established
    database_id: str                        # persisted database UUID
    problems: tuple[DatabaseProblem, ...]    # shared's observations, preserved

class NativeStorage(StorageIf):               # implements gyldan_core.StorageIf
    def __init__(self, *, segment_size: int | None = None) -> None: ...   # a database in memory

    @classmethod
    def create(cls, folder: PathLike, name: str, *,
               segment_size: int | None = None) -> "NativeStorage": ...

    @classmethod
    def open(cls, folder: PathLike, database_id: str | None = None, *,
             name: str | None = None, root_journal: str | None = None,
             read_only: bool = False,
             segment_size: int | None = None) -> "NativeStorage": ...

    @staticmethod
    def databases(folder: PathLike) -> list[DatabaseInfo]: ...

    def get_handle(self, key: str) -> Handle: ...
    def transaction_outcome(self, handle_uuid: str,
                            transaction_uuid: str) -> TransactionOutcome: ...  # PY-106; gyldan_core value
    def opened(self) -> Opened: ...           # PY-5: for the root's unit
    def units_opened(self) -> list[tuple[str, Opened]]: ...   # PY-5: the UUID of a unit's handle, as text, and what opening the unit did
    def close(self) -> None: ...              # PY-19
    def reopen(self) -> None: ...             # PY-50
    def is_closed(self) -> bool: ...
    def is_read_only(self) -> bool: ...
    def folder(self) -> Path | None: ...      # absolute (PY-17); None in memory
```

The handle and instance classes it returns implement `gyldan_core.Handle` and
`gyldan_core.ConceptInstance`.

In this proposed opening signature, `name` selects the stem and `root_journal`
selects the filename through gyldan-shared. `database_id` retains explicit
UUID selection. Supplying more than one selector is refused before opening;
with none, shared applies PY-4's sole-database rule. A string is never guessed
to be a stem, filename or UUID from its spelling. Listing preserves the
provider's diagnostics and any entries with unavailable symbolic fields;
the wrapper neither invents a name nor silently drops a damaged set. These
spellings do not choose filename suffix syntax or extensions, which belong
to the catalogue's format contract.

For tests only (PY-57, PY-66), and no part of the interface a program uses:

```python
def _set_boot_identity(identity: bytes | None) -> None: ...             # None: the system's own
def _set_commit_hook(hook: Callable[[str], None] | None) -> None: ...   # called with each point's name
def _set_rebuild_hook(hook: Callable[[str], None] | None) -> None: ...
def _set_id_source(ids: Callable[[], str] | None) -> None: ...          # in memory only; None: the system's own
```

`_set_commit_hook` and `_set_rebuild_hook` pass on what gyldan-shared tells a
test's `Watch` (SHR-9, PY-57).

What each call of `gyldan_core` is in gyldan-core's terms is given by the
table of gyldan-core-py (PYC-3), and the native module makes those calls.
Beyond them a call makes only the reads its checks need:
`own_property_definitions` for `define_property` (PY-53), and `concept_of`
and `try_get` for `use_property` (PY-54). `get_property` is `reading`, as
that table gives it (PY-16, PY-56).

What each call this module adds is (PY-3):

| Python call | What it is |
| --- | --- |
| `NativeStorage()` | gyldan-memory's `Database::create`, then its `open` for a storage over that database |
| `NativeStorage.create` | gyldan-shared's `create`, with the chosen database stem |
| `NativeStorage.open` | gyldan-shared's directory-only, symbolic-selector or database-UUID `open` route |
| `NativeStorage.databases` | gyldan-shared's `list`, preserving each database's stem, root-journal filename and UUID |
| `NativeStorage.opened`, `units_opened` | What `create` or `open` returned for the root's unit, and gyldan-shared's `opened` for every unit |
| `NativeStorage.close` | Letting go of the storage and of every handle made from it (PY-19) |
| `NativeStorage.reopen` | In memory: gyldan-memory's `open` for a new storage over the database it kept. In a folder: gyldan-shared's `open` again, as first opened (PY-50) |

The object layer, module `gyldan.objects`:

```python
class Transaction:
    change_number: int | None                 # set once the block has committed (PY-71)

class ObjectHandle:
    def __init__(self, handle: Handle) -> None: ...
    def get_version(self) -> Version: ...                      # as gyldan_core.Handle.get_version (PY-103)
    def get(self, instance_id: str) -> object: ...
    def get_concept(self, name: str) -> object: ...
    def get_class(self, concept) -> type: ...                  # concept: a name or a concept's object
    def create(self, concept, **properties) -> object: ...     # PY-86
    def transaction(self) -> ContextManager[Transaction]: ...  # PY-29, PY-70, PY-89
    def at(self, version: Version | int) -> "ObjectHandle": ...   # PY-88, PY-103
    def create_handle(self, mode: HandleEnum | None = None, *, links=None, parents=()) -> "ObjectHandle": ...
    def ancestor(self, id=None, *, path=None) -> "ObjectHandle": ...
    def branches(self) -> tuple[Branch, ...]: ...
    def merge(self, *, parent: "ObjectHandle | None" = None) -> int: ...
    def merge_to_parent(self, keys, *, parent: "ObjectHandle | None" = None) -> int: ...

def instance_id(obj: object) -> str: ...
def current(obj: object) -> object: ...       # PY-78
```

A concept is defined through the same calls (PY-72, PY-73):

```python
with handle.transaction():
    book = handle.create("concept", name="Book")
    book.properties["title"] = handle.create(
        "property", name="title", property_type="string", required=False)
    book.properties["tags"] = handle.create(
        "property", name="tags", property_type="string", required=False, shape="list")

with handle.transaction() as tx:
    dune = handle.create("Book", title="Dune")
    dune.tags.append("classic")
made_at = tx.change_number
```

Queries, module `gyldan.query`; `gyldan.objects` gives `query` too:

```python
def query(cls: type) -> "Query": ...          # cls: a class made by an ObjectHandle

class Query:
    def __getattr__(self, name: str) -> "PropertyTerm": ...   # a term for each property
    def where(self, condition: "Condition") -> "Query": ...   # this query's condition and that one
    def __iter__(self) -> Iterator[object]: ...               # runs the query
    def first(self) -> object | None: ...

class PropertyTerm:
    # ==, !=, <, <=, >, >= each give a Condition
    def between(self, lower, upper) -> "Condition": ...
    def is_in(self, values) -> "Condition": ...
    def exists(self) -> "Condition": ...
    def missing(self) -> "Condition": ...
    def contains(self, value) -> "Condition": ...             # substring or whole entry
    def has_key(self, key) -> "Condition": ...                # some entry has this key
    def __getitem__(self, key) -> "PropertyTerm": ...         # the entry with this key

class Condition:
    # combined with &, | and ~
    ...
```

What each applies to (PY-44, PY-45):

| Written on a term `t` | Holds when | Applies to |
| --- | --- | --- |
| `t == v`, `t != v` | The value equals `v`; `!=` is its negation | A single value or a reference |
| `t < v`, `t <= v`, `t > v`, `t >= v` | The value is in that range | A single value that is text, bytes, a number, a `bigint` or a boolean |
| `t.between(lo, hi)` | `lo <= value <= hi`; either bound may be `None` | The same |
| `t.is_in(values)` | The value equals one of `values` | A single value or a reference |
| `t.exists()`, `t.missing()` | The property has a value, or an entry; `missing` is its negation | Any property, and one entry |
| `t.contains(v)` | The value contains the same-kind substring `v` | A single or selected text or bytes value |
| `t.contains(v)` | Some entry equals `v` | A whole list or map |
| `t.has_key(k)` | There is an entry under key `k` | A list or map |
| `t[k]`, then any of the first five rows | The entry under key `k` satisfies it | A list or map; the entry is a single value or a reference |

For example:

```python
Book = handle.get_class("Book")
q = query(Book)
for book in q.where((q.title == "Dune") | (q.pages >= 400)):
    print(book.title)
```

Folders, module `gyldan.folders`: `install_folders(handle)`, which gives the
folder-entry class and the folder class; `allow_in_folders(concept)`;
`add(folder, entry)`, `remove(folder, entry)`, `contains(folder, entry)`,
`entries(folder)`, `folders_of(entry)`, `walk(folder)`.

The Phase 3 candidate provides migration preflight and staging in
`gyldan.migrations`. On a fresh database, install the migration vocabulary
in a caller transaction before preparing the first change. Installation is
repeatable. Configure the built-in runner on the idle publishing endpoint
when the database's stored Python is trusted. Pass a runner to configure a
custom host or `None` to clear the runner.

The `proposal` can be a normalized Core Python proposal or a mapping with
a decorated `definition` and optional `name`, `validator_policy`, and
`migrator`. The `migrator` mapping supplies `source` and `class_name`.

```python
from gyldan.migrations import (
    check_migrations,
    configure_runner,
    install,
    prepare_schema_change,
    stage_schema_change,
)

configure_runner(handle)
with handle.transaction():
    install(handle)

prepared = prepare_schema_change(handle, proposal)
report = check_migrations(prepared)
if report.eligible:
    with handle.transaction() as transaction:
        stage_schema_change(transaction, prepared, report.token)
```

`check_migrations(prepared, *, report=None)` returns the assessment summary
and streams rows to the supplied callback. Staging leaves the same publishing
transaction open. Normal context exit commits it, and `handle.rollback()`
discards the staged change.
`migration_view(record)` exposes each generated converter object's raw
record view. The plan shows a field split, a default-only addition, and
validator tightening. [Authoring examples](../../dev-docs/MIGRATION_IMPLEMENTATION_PLAN.md#authoring-examples),
[migration contract](../../dev-docs/MIGRATION_CONTRACT.md#5-pythoncore-py-contracts-and-oldnew-record-semantics).

## Tests required

- The conformance suite of gyldan-core-py, on a database in memory and on one
  in a folder.
- PY-4: create named databases in one folder, list their names, root-journal
  filenames and UUIDs, and select by stem, root-journal filename or UUID.
  Directory-only open succeeds only for one logical database, regardless of
  how many child journals or segments it owns. None, several, conflicting
  selectors and duplicate root journals produce named refusals. Related-file
  stems follow the catalogue convention; header membership is not inferred
  from a common prefix. Listing preserves provider diagnostics and unavailable
  names for damaged sets. The wrapper delegates all naming and selection.
- The same random run on gyldan-test-py and on the native module, with every
  result compared, including the class of every error raised. Both are given
  the same source of ids (PY-66).
- PY-5: a database opened as found, one brought up to date, one rebuilt, one
  healthy database opened to read only and one opened while another writer holds the lock
  each say so, and each reads what was committed or published. A child's
  unit says what its opening did once a handle of it is used. A storage in
  memory says opened as found.
  Pause a rebuild and check `DatabaseRefused` with reason `rebuilding` for
  affected current reads, new transactions and fresh opens needing that
  state; after completed
  publication, they expose the final handle-local change. Previously
  captured complete reads may finish, and retained stale objects stay
  readable. Provider read-only checks take no
  locks, and healthy writable opens exclude rebuild.
- PY-6 and PY-104: each of the five classes raised for its kind, with its
  reason; each refusal of a create and of an open raised as
  `DatabaseRefused` with its reason.
- PY-106: preserve both UUIDs on an uncertain-commit error, open a fresh
  storage at the same database location, and query the requested handle's
  attempt. Compare all three statuses with the provider, including committed lifecycle operations
  with no change number, partial evidence and still-live attempts. A result
  never triggers automatic retry or makes old objects writable. Verify
  fresh retry UUIDs and the conditions for reusing a handle-local change
  number.
- PY-107: retain API objects and local edits after commit I/O failure. Read
  scalars, defaults, collections, references and properties never read before
  the failure, including after fresh-session recovery and later allocation.
  Check the provider's retained view, not just cache hits. Mutation, starting
  or completing transactions, new handles/fixed views and failed-session
  reopen produce the named stale-state error; a fresh storage and an outcome answer do not revive old
  objects. Explicit close still invokes its separate refusal/lifetime rules.
- PY-12 and PY-60 to PY-62: a value and a key of every kind out and back,
  `1`, `1.0`, `True` and `"1"` as four keys, and each refusal.
- PY-103: a child and its parent each number their own changes, so that a
  commit in one leaves the other's latest number as it was; `at` and the
  history calls of each take and give that handle's own numbers, or name
  the layer with the number.
- PY-16: a writer commits between the parts of one read that needs a default;
  the answer is one state's.
- PY-53 to PY-56: each rule, and each refusal with nothing written.
- PY-17, PY-58 and PY-59: a storage made from a relative path, used and
  reopened after the working directory changes; an empty path; a path that
  is not valid UTF-8.
- PY-18: a folder and a file that cannot be read, written or mapped each
  raise `OSError`.
- PY-9, with PY-19, PY-50 and PY-51: closing with a transaction open, closing
  twice, handles after a reopening, a storage in memory and one in a folder
  each reopened and reading what was committed, a storage opened to read
  only and reopened, and a storage closed while a read, a history call and a
  write convert their arguments.
- PY-10 and PY-52, in memory and in a folder: in the child every call on the
  storage, on a handle of it and on an object of it is refused by name, and
  so is `reopen`. Letting go of it there, by closing, by discarding and by
  the child's exit, changes no byte of any file of the parent's and frees no
  lock of the parent's. The parent, with a transaction open across the fork,
  goes on and commits.
- PY-105: a storage in memory and two storages of one folder's database open
  at once in one process; the two take turns as writers and each reads what
  the other commits.
- Several processes: readers while another writes; a writer killed while
  others read, at random instants and at each named point of a commit that
  gyldan-shared offers a test (PY-57); two writers taking turns. Each
  follows PY-67, and a test checks that a failure reports the seed.
- The object layer's whole suite twice: on gyldan-test-py and on the native
  module.
- The object layer on a database in a folder that is closed and opened again:
  classes, queries and folders give the same answers from the stored
  definitions alone, a definition changed after a reopening is honoured by
  the next, and a handle fixed at an earlier change still shows the earlier
  definition.
- PY-23, PY-24 and PY-97, by counting the reads of definitions and of values
  made to the store: a second read of an attribute makes none, on a handle
  with no transaction open and on one fixed at a change; after another
  writer commits, the next read gives the new value; a property with no
  value is not read twice either.
- Classes: PY-72 and PY-73, with a Python name for a property and for a
  concept; PY-79 to PY-81 and PY-90, by counting what is generated; each
  refusal of PY-87; PY-88; PY-91, with properties named `current` and
  `instance_id`; PY-92, with weak references; PY-95; PY-98, with a
  definition changed and committed in the parent of an overlay while the
  overlay has a transaction open.
- Transactions: PY-29 and PY-70; PY-71, also for a transaction that changed
  nothing; PY-89, also when the store's rollback raises; each refusal of
  PY-86.
  For PY-89, write and run a query that flushes the pending edits, then raise
  a body exception. Check that rollback publishes no change, reopening and
  replay preserve the prior committed state, and objects discard edits and
  remain reusable even when rollback raises. Uncommitted journal records may
  remain; the test does not require an empty journal or no emitted bytes.
- Attributes: PY-82; PY-83 and PY-84, by counting the writes that reach the
  store, with a list edited and put back and an integer changed to the equal
  float; PY-85 and PY-93, with one wrong entry in a list; PY-74 and PY-75,
  with an append, an insert, a shorter list, a changed and a deleted key, an
  earlier view and a child handle; PY-99, with `1`, `1.0` and `True` given
  as keys of one map and a key that cannot be turned to the map's kind;
  PY-76 and PY-77, with a target of the wrong concept and one of another
  database; PY-78.
- Queries: every comparison and named test, on each shape it applies to; each
  mistake of PY-38 and of PY-42 to PY-44; the meanings of PY-45, with an
  instance that has no value and whose default is the value compared; a
  query on a class whose concept others extend (PY-46); a query inside a
  transaction that commits and one that fails (PY-40); and the same results
  on gyldan-test-py and on the native module.
  Query and no-condition listing supply actual concept/captured-view/class
  metadata for cold derived-class construction without follow-up reads
  (PY-41, PY-46). Cover repeated concepts and recursive schema references
  without eagerly loading every result's property values. Lookup, query and
  references reuse the original ObjectHandle's canonical object; repeated
  runs do not rebind it. In a transaction, schema metadata is stamped with
  the starting committed schema while matching includes staged values;
  materializing an uncommitted concept is refused.
- Folders: PY-47, with an entry in several folders, a cycle, an earlier view
  and a child handle; each refusal of PY-48; PY-49, installed twice.
- PY-94: the kept output of the `yidl` templates is what they produce.
- *Later.* Migrations: a chain of several, read through and converted; a
  change with no migration refused; every value at an earlier change read as
  it was after a conversion (PY-101); a run that converts several instances
  and fails part way leaves none converted, and starts and ends no
  transaction itself (PY-102).

## Out of scope

- The model and the interface themselves: gyldan-core and gyldan-core-py.
- Any other language.

## Settled choices

Choices that need no further decision.

- **One package.** The native module and the object layer are both in
  `gyldan` (PY-15).

## Deferred

Not in the first build. Each is an addition that can be made later without
undoing what is built first.

- **Migrations:** PY-30 to PY-36, PY-101 and PY-102.
- **Calls beyond the interface.** Settled with the Python interface, when work
  on the Python repositories starts; see gyldan-core-py. Query, listing,
  conditions and result support under PY-41/PY-46 are required now and
  excluded from this deferral.
- **Multiple-parent handle inheritance.** Direct-parent metadata uses a
  UUID list, but first-build creation and merge calls remain single-parent
  (PYC-40). This is unrelated to concept or generated-class inheritance.
- **More functions on an object.** The first build has `instance_id` and
  `current`. Later ones give, for an object: the handle it belongs to; the
  change its reads are based on; the last change to its instance; the
  instance as it was before that change; the properties that change touched;
  and, for each property, the change that last wrote it.

Decisions that go with them, to be made then:

- **How the expression of PY-36 is evaluated,** and by what. If Python
  evaluates it, the database calls back into Python to read an old instance,
  and the evaluator is given to the storage when it is opened or to each
  handle. If the database evaluates it, the expressions are a small language
  of their own.
- **Which calls beyond the interface the native classes keep** (see the deferred additions in gyldan-core-py).
- **Object-layer additions are now implemented** by Core Py PYC-43.
  See its [API addendum](../../gyldan-core-py/dev-docs/OBJECT_LAYER_API.md).
  Query/list support uses the same PYC-42 types, and the shared Python Query
  module follows PYC-44. Native providers still need to implement that expanded
  contract; this does not claim a native binding is built.

## Open decisions

1. **An object kept from before its concept's definition changed** (PY-81).
   It keeps its old class, and a lookup gives a second object for the same
   instance, so two objects could hold edits for one instance in one
   transaction. Either the old object goes on working against the old set of
   properties; or using it is refused, so that the caller looks the instance
   up again; or the edits are held for the instance and not for the object,
   so that an instance has one set of edits whatever its class.
2. **Repeated views of one change** (PY-79, PY-80). Either `at(n)` gives one
   view for each change, so that two calls share their classes and objects;
   or each call gives a view of its own, and "one object for an instance"
   holds for each call separately.
3. **Settled: objects after commit I/O failure.** PY-107 retains them as
   readable, stale objects with their local edits. Mutations and failed-session
   reopening are refused; a fresh storage never revives old objects. PY-106
   supplies outcome lookup through a fresh storage at the same location.
4. **A stored reference that no longer fits its property** (PY-76, PY-77),
   as after the property's target concept is changed. On a read it is either
   returned as it is, read as `None`, or refused by name.
5. **Settled: maps follow Query keys.** PY-99 now uses mixed tagged keys;
   no homogeneous-key declaration/default and no `key_type` field is needed.
   `element_type`/`value_type` retain their entry-value meanings.
6. **A required property with no value.** PY-82 as written reads it as
   `None`. The other choices are to refuse the read by name, or to refuse the
   commit that would leave it without a value.
7. **A reference to an object of another handle** (PY-77). Either an object
   of another handle of the same database is accepted, by the instance it
   names, and then read through the owner's handle; or it is refused, as a
   query (PY-43) and a folder (PY-48) refuse it, and the caller looks the
   instance up in the owner's handle first.
8. **Threads** (PY-11, PY-68). Either every call on a storage, on its
   handles and on its object handles is made by one thread at a time, and
   the caller sees to it; or a transaction belongs to the thread that opened
   it, other threads use the handle only when none is open, and a handle
   fixed at a change is read from any thread (MEM-10 of gyldan-memory).
   Whichever is chosen, what handles share, such as what is generated for a
   definition (PY-80), is safe under it.
9. **Folders** (PY-47). Whether a folder may hold itself or a folder that
   holds it, which nothing refuses as written, or that is refused. Whether a
   folder keeps an order of its entries. Whether the names of a folder's
   entries are unique, and whether an entry is found by a path of names.
   Whether a concept can itself be an entry. Whether an entry records the
   folders that hold it, so that listing them needs no query.
10. **Whether generated code is kept between processes** (PY-23). Either
    each process generates what it needs; or compiled code is kept outside
    the process, keyed by what PY-90 lists, the version of the generator and
    the settings of the compiler, and a test shows that a fresh process gets
    the class of an unchanged definition without generating it.
