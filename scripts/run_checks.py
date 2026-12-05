"""Run the management/sensitivity/sanity checks without pytest and print a readable report.
Usage: python scripts/run_checks.py   (from the repository root)"""
import importlib
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
mod = importlib.import_module("tests.test_management_and_sanity") if (Path("tests/__init__.py").exists()) else None
if mod is None:
    import importlib.util
    spec = importlib.util.spec_from_file_location("t", "tests/test_management_and_sanity.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

fails = 0
for name in sorted(n for n in dir(mod) if n.startswith("test_")):
    try:
        getattr(mod, name)()
        print(f"PASS  {name}")
    except Exception as e:
        if type(e).__name__ == "KnownGap":
            print(f"XFAIL {name}: {e}")
            continue
        fails += 1
        print(f"FAIL  {name}: {type(e).__name__}: {e}")
        if "-v" in sys.argv:
            traceback.print_exc()
print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
