# Released YIDL feasibility check

Checked 16 November 2026. This is a small dependency check for PY-22, not a
Gyldan implementation test or a qualification of every target platform.

The released [YIDL 0.1.4 package](https://pypi.org/project/yidl/0.1.4/) exposes
the Python concept API for current braced `.yidl` declarations. Its
`yidl-compile` command serves an older frontend. The official
[first-generator example](https://owebeeone.github.io/yidl/start/first-generator/)
demonstrates declaration compilation, generated runtime preparation, fact
construction, assembly and execution of the resulting Python AST. That is the
route selected for Gyldan's maintained templates.

## Check performed

The host's default Python was 3.11, below the package's Python 3.12 minimum.
An already installed CPython 3.13 executable was used through an isolated
`uv run --no-project` environment with released `yidl==0.1.4`. No workspace
dependency, source, build metadata or external repository was changed.

The test fetched the maintainer's two tutorial files at the immutable release
commit `f1ef88fb1ec6217f13391caf08d8a23bf153c11d`, loaded its Python driver as a
real module, and ran `generate()` with Astichi's Python lowering engine. The
temporary example directory was removed automatically. The observed result:

```text
Python: 3.13.12
YIDL: 0.1.4
Astichi: 1.1.5 (resolved by the released package)
Generated Point values: [3, 4]
Generated parameter order: ['x', 'y']
```

The driver also asserted its generated class's slotted representation and
source behavior. An initial diagnostic harness used an unregistered `exec`
namespace, which broke Python dataclass module lookup before generation. Using
normal import machinery fixed the harness; it was not a YIDL defect.

## Reproduction

Use an installed Python 3.12+ executable in place of `python3.13` if needed.
This runs the release's own example and keeps all example files temporary:

```sh
ASTICHI_LOWER_ENGINE=python uv run --no-project --python python3.13 --with yidl==0.1.4 python - <<'PY'
import importlib.metadata
import importlib.util
import pathlib
import sys
import tempfile
import urllib.request

revision = "f1ef88fb1ec6217f13391caf08d8a23bf153c11d"
base = f"https://raw.githubusercontent.com/owebeeone/yidl/{revision}/example/documentation/"
with tempfile.TemporaryDirectory(prefix="gyldan-yidl-check-") as folder:
    root = pathlib.Path(folder)
    for name in ("classes.yidl", "generate.py"):
        (root / name).write_bytes(urllib.request.urlopen(base + name).read())
    spec = importlib.util.spec_from_file_location("feasibility_check", root / "generate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    result = module.generate()
    print({
        "python": sys.version.split()[0],
        "yidl": importlib.metadata.version("yidl"),
        "astichi": importlib.metadata.version("astichi"),
        "observations": dict(result.observations),
    })
PY
```

## Design consequence and limits

A released supported route demonstrably generates executable Python classes.
There is no evidence here that modifying YIDL or introducing a new generator
is necessary. Gyldan will own its schema rows, templates, runtime binding and
cache policy, while consuming YIDL through that route.

This check does not demonstrate Gyldan getters/setters, inheritance, reference
rebinding, typed collection keys or the query facade. The implementation agent
must next exercise one generated property over gyldan-test-py, then inheritance
and a keyed property, before expanding the templates. Failures must first be
reproduced with the supported package API; a preferred private generator route
failing is not evidence that the dependency must change. Exact dependency
versions for a released Gyldan wheel remain a packaging decision with that
compatibility fixture as evidence.
