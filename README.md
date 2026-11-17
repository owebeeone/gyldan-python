# gyldan-python

Python 3.12+ objects, transactions, queries and folders over `gyldan-core-py`.
The object layer runs on `gyldan-test-py` without any C++ module. Classes are
generated from committed concept metadata using released YIDL templates.

```python
from gyldan import ObjectHandle, instance_id, query
from gyldan_testing import MemoryStorage

database = MemoryStorage()
handle = ObjectHandle(database.get_handle("example"))
with handle.transaction():
    book = handle.create("concept", name="Book")
    book.properties["title"] = handle.create(
        "property", name="title", property_type="string", required=False
    )
with handle.transaction():
    dune = handle.create("Book", title="Dune")
q = query(handle.get_class("Book"))
assert q.where(q.title == "Dune").first() is dune
```

The distribution supplies the pure object layer. The separate `gyldan-shared-py`
plugin exposes native file-backed catalog/session and logging controls; full
native Core model handles and migrations remain separate work, not emulated here.
See `dev-docs/IMPLEMENTATION.md` for the shared API, tagged map keys, provenance
and validation scope.

Diagnostic configuration forwards to the selected provider:

```python
import gyldan
from gyldan_shared import Catalog

with Catalog("./data").open() as database:
    path = gyldan.enable_logging(database, "debug")
    gyldan.set_log_level(database, "warning", category="files")
    gyldan.disable_logging(database)
```

`enable_logging_in(database, directory, level="warning")` selects a directory.
The native Shared plugin owns worker startup, joining and normal-interpreter-exit
cleanup. Its Python-only `GYLDAN_ENABLE_LOGS` switch enables logging during native
opening. The reference-memory package remains separate and does not acquire a
native file logger through this facade.

Proven staging failures roll back live object and collection state while
allowing a new transaction in the same open session. See the
[rollback contract and 15-profile GCI qualification](dev-docs/STAGING_ROLLBACK_VALIDATION.md).
