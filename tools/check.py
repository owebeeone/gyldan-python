"""Build/install the three Python wheels and test the object layer on Test Py."""

import os
import subprocess
import sys
import venv
from pathlib import Path


def run(*args, cwd=None):
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["ASTICHI_LOWER_ENGINE"] = "python"
    subprocess.run([str(x) for x in args], cwd=cwd, env=env, check=True)


def main():
    root = Path(__file__).resolve().parents[1]
    core, reference = root.parent / "gyldan-core-py", root.parent / "gyldan-test-py"
    build = Path(sys.argv[1]).resolve()
    build.mkdir(parents=True, exist_ok=True)
    environment = build / "python-env"
    if not (environment / "pyvenv.cfg").exists():
        # POSIX relocatable interpreters find their shared library relative to
        # the original executable. Keep that identity through a symlink.
        venv.EnvBuilder(with_pip=True, symlinks=os.name != "nt").create(environment)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    wheels = build / "wheels"
    wheels.mkdir(exist_ok=True)
    run(
        python,
        "-m",
        "pip",
        "wheel",
        "--no-deps",
        "--wheel-dir",
        wheels,
        core,
        reference,
        root,
    )
    run(
        python,
        "-m",
        "pip",
        "install",
        "--force-reinstall",
        *sorted(wheels.glob("gyldan_*.whl")),
        "pytest>=8",
    )
    run(python, "-m", "pip", "check")
    run(
        python,
        "-I",
        "-c",
        "import gyldan, sys; "
        "assert 'gyldan_testing' not in sys.modules; assert 'pytest' not in sys.modules; "
        "assert not any(x.endswith('._native') for x in sys.modules); "
        "from gyldan_testing import MemoryStorage; "
        "s=MemoryStorage(); h=gyldan.ObjectHandle(s.get_handle('consumer')); "
        "assert h.get_class('concept').__name__=='Concept'",
    )
    run(python, root / "tools" / "compile_generator.py", "--check")
    run(
        python,
        "-c",
        "import json,platform; print('PYTHON_ENVIRONMENT '+json.dumps({"
        "'version':platform.python_version(),'system':platform.system(),'machine':platform.machine()}))",
    )
    run(
        python,
        "-m",
        "pytest",
        "-q",
        "--import-mode=importlib",
        "-p",
        "no:cacheprovider",
        "--junitxml=" + str(build / "pytest.xml"),
        core / "tests",
        reference / "tests",
        root / "tests",
        cwd=build,
    )


if __name__ == "__main__":
    main()
