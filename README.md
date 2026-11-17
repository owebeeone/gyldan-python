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

The distribution currently supplies the pure object layer. Native bindings,
filesystem providers and migrations are separate work, not emulated here.
See `dev-docs/IMPLEMENTATION.md` for the shared API, tagged map keys, provenance
and validation scope.

Proven staging failures roll back live object and collection state while
allowing a new transaction in the same open session. See the
[rollback contract and 15-profile GCI qualification](dev-docs/STAGING_ROLLBACK_VALIDATION.md).
