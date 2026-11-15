# gyldan-python: requirements

Status: 16 November 2026. Requirements, with proposed interfaces. A signature
marked *proposed* is a starting point for review, not a decision.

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
  database in a folder.
- **PY-2.** It is written against the abstract interface of gyldan-core, and
  against the calls gyldan-memory and gyldan-shared offer to make and open a
  database. It reaches into nothing beneath them: no segment, no journal
  file, no lock.
- **PY-3.** It adds no meaning of its own. Each Python call is one call, or a
  fixed few, of gyldan-core, and this repository says which.
- **PY-4.** A database is made in memory, created in a folder, or opened from
  a folder, to read and write or to read only. A folder that holds several
  databases is opened by naming one.
- **PY-5.** Opening says what it had to do: opened as found, brought up to
  date, or rebuilt.
- **PY-6.** Every error of gyldan-core, gyldan-memory and gyldan-shared
  reaches Python as a class of gyldan-core-py, with its named reason. No
  error reaches Python as a bare runtime error.
- **PY-7.** Turning a C++ error into a Python one is registered so that it
  costs the same whatever other native modules the program has loaded.
- **PY-8.** A read of a value that is not there goes through a call that
  raises nothing on either side.
- **PY-9.** A storage can be closed and opened again. Using a closed storage
  or a handle of one is refused by name.
- **PY-10.** A storage opened before a `fork` is closed in the child. The
  child opens its own.
- **PY-11.** Calls that may wait, such as a commit on files, release the
  interpreter's lock while they wait.
- **PY-13.** The native module is built and tested on macOS, Linux and
  Windows.
- **PY-14.** Its tests are written for `pytest`.
- **PY-15.** It is installed as `gyldan-python` and imported as `gyldan`,
  an ordinary package. The object layer, folders and migrations are its
  modules `gyldan.objects`, `gyldan.folders` and `gyldan.migrations`.
- **PY-12.** Values cross the boundary without loss: a Python `int` of any
  size, a float, text, a boolean, `None` and a reference, each with its
  property type.

### The object layer

- **PY-20.** It is written against gyldan-core-py and nothing below it. It
  runs unchanged on the native module and on gyldan-test-py.
- **PY-21.** For a concept it gives a Python class, generated from the
  concept's definition as a handle sees it. An instance of the concept is an
  object of that class; its properties are attributes.
- **PY-22.** The classes are generated with the released `yidl` package.
  Class source is produced by `yidl` templates, not by joining text in
  Python.
- **PY-23.** A class is generated once for a definition and kept. Reading an
  attribute does not read the concept's definitions again; what a class knows
  of its definition is valid for the change it was generated at.
- **PY-24.** Reading an attribute costs one read of the store, and two when a
  default has to be found.
- **PY-25.** A concept that extends another gives a class that extends the
  other's class.
- **PY-26.** A concept can be made by writing a Python class, and the two
  stay in step.
- **PY-27.** A query is written against a generated class. The query has a
  term for each property of the class, named as the class names it.
- **PY-37.** A condition is built from terms: with `==`, `!=`, `<`, `<=`, `>`
  and `>=`; with named tests for a range, one of several values, having a
  value, and having none; and, for a property with many entries, with tests
  that an entry has a given value or a given key, and with a term for one
  entry by its key. Conditions combine with `&`, `|` and `~`.
- **PY-38.** Every mistake is raised while the condition is built, before
  anything is read: a property the class does not have; a value of the wrong
  type; a range on a reference; a condition from another class or another
  view.
- **PY-39.** A query runs when it is iterated, and yields objects of the
  class. Each run answers as of the view's version when it starts. `first()`
  gives one matching object or `None`.
- **PY-40.** A query run inside a transaction sees what the transaction's
  objects show: their unwritten edits are written to the store's transaction
  before the query runs.
- **PY-41.** The condition reaches the store as a condition tree and the
  store evaluates it. The object layer filters nothing itself. A query with
  no condition is the store's listing of the concept's instances.
- **PY-28.** Folders are ordinary concepts supplied here: an instance can be
  put in a folder, taken out, and listed, and folders can hold folders.

### Migrations

- **PY-30.** *Later.* A change to a concept's definition is made inside a block that
  records the definition before and after, and the migration between them.
- **PY-31.** *Later.* A migration is a function from an instance as the old definition
  saw it to the instance as the new one sees it. It is kept with the database,
  between exactly those two definitions.
- **PY-32.** *Later.* A database refuses a change to a definition that comes with no
  migration, once migrations are in use.
- **PY-33.** *Later.* An instance written under an older definition is read through
  the chain of migrations to the current one. It can also be converted and
  stored once.
- **PY-34.** *Later.* A migration can be checked against the instances that exist
  without changing any of them.
- **PY-35.** *Later.* When a concept's definition changes, the new definition is
  compared with the old. If every existing instance already satisfies the
  new one, no migration is needed. If not, for example when a new property
  is required and has no default, a migration is required.
- **PY-36.** *Later.* A migration can be declared by one call on the class that says,
  for each property the old instances lack, how its value is found from the
  old instance. For example
  `migrate(Person, full_name="old.first + ' ' + old.last")`.

## Interface (proposed)

Module `gyldan`.

```python
class Opened(Enum):
    AS_FOUND = "as_found"
    BROUGHT_UP_TO_DATE = "brought_up_to_date"
    REBUILT = "rebuilt"


class NativeStorage(Storage):                 # implements gyldan_core.Storage
    def __init__(self) -> None: ...           # a database in memory

    @classmethod
    def create(cls, folder: PathLike, *, segment_size: int | None = None) -> "NativeStorage": ...

    @classmethod
    def open(cls, folder: PathLike, database_id: str | None = None, *,
             read_only: bool = False) -> "NativeStorage": ...

    @staticmethod
    def databases(folder: PathLike) -> list[str]: ...

    def get_handle(self, key: str) -> Handle: ...
    def opened(self) -> Opened: ...           # PY-5
    def close(self) -> None: ...
    def reopen(self) -> None: ...
    def is_closed(self) -> bool: ...
    def is_read_only(self) -> bool: ...
    def folder(self) -> Path | None: ...
```

The handle and instance classes it returns implement `gyldan_core.Handle` and
`gyldan_core.ConceptInstance`.

The object layer, module `gyldan.objects`:

```python
class ObjectHandle:
    def __init__(self, handle: Handle) -> None: ...
    def get_version(self) -> int: ...
    def get(self, instance_id: str) -> object: ...
    def get_concept(self, name: str) -> object: ...
    def get_class(self, concept) -> type: ...
    def create(self, concept, **properties) -> object: ...
    def transaction(self) -> ContextManager[None]: ...
    def at(self, change_number: int) -> "ObjectHandle": ...
    def create_handle(self, mode: HandleMode) -> "ObjectHandle": ...

def instance_id(obj: object) -> str: ...
```

Queries, module `gyldan.query`:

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
    def contains(self, value) -> "Condition": ...             # some entry has this value
    def has_key(self, key) -> "Condition": ...                # some entry has this key
    def __getitem__(self, key) -> "PropertyTerm": ...         # the entry with this key

class Condition:
    # combined with &, | and ~
    ...
```

For example:

```python
Book = handle.get_class("Book")
q = query(Book)
for book in q.where((q.title == "Dune") | (q.pages >= 400)):
    print(book.title)
```

Folders, module `gyldan.folders`: `install_folders(handle)`,
`allow_in_folders(concept)`, `add(folder, entry)`, `remove(folder, entry)`,
`contains(folder, entry)`, `entries(folder)`, `folders_of(entry)`,
`walk(folder)`.

Migrations, module `gyldan.migrations`: `install(handle)`,
`schema_change(handle, concept, name=None)` as a context manager whose value
has `migrate(function)`, `run_migrations(handle, concept)`,
`check_migrations(handle, concept)`, and the errors `MigrationFailed` and
`SchemaChanged`.

## Tests required

- The conformance suite of gyldan-core-py, on a database in memory and on one
  in a folder.
- The same random run on gyldan-test-py and on the native module, with every
  result compared, including the class of every error raised.
- Each of PY-9 and PY-10.
- Several processes: readers while another writes; a writer killed while
  others read; two writers taking turns.
- The object layer's whole suite twice: on gyldan-test-py and on the native
  module.
- PY-23 and PY-24, by counting the calls made to the store.
- Queries: every comparison and named test; each mistake of PY-38; a query
  inside a transaction; and the same results on gyldan-test-py and on the
  native module.
- *Later.* Migrations: a chain of several, read through and converted; a
  change with no migration refused.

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

- **Migrations:** PY-30 to PY-36.
- **Calls beyond the interface.** Settled with the Python interface, when work
  on the Python repositories starts; see gyldan-core-py.

Decisions that go with them, to be made then:

- **How the expression of PY-36 is evaluated,** and by what. If Python
  evaluates it, the database calls back into Python to read an old instance,
  and the evaluator is given to the storage when it is opened or to each
  handle. If the database evaluates it, the expressions are a small language
  of their own.
- **Which calls beyond the interface the native classes keep** (see the deferred additions in gyldan-core-py).

## Open decisions

None.
