"""One command for the whole check:  python run_all.py
1) runs the spec tests, 2) answers the pilot and rollout questions, 3) grades both with the official check.py.
Writes pilot.jsonl and rollout.jsonl next to this file. Works on Windows, macOS and Linux."""
import subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable


def step(title, cmd):
    print(f"\n=== {title}\n$ {' '.join(Path(c).name if i < 2 else c for i, c in enumerate(cmd))}")
    t = time.perf_counter()
    r = subprocess.run(cmd, cwd=HERE)
    print(f"--- {'ok' if r.returncode == 0 else 'FAILED'} in {time.perf_counter() - t:.2f}s")
    return r.returncode == 0


ok = step("Spec tests", [PY, "-m", "unittest", "discover", "-s", "tests"])
for size, name in (("1000", "pilot"), ("10000", "rollout")):
    ok &= step(f"Answer {size}-person questions", [PY, str(HERE / "solve.py"), str(HERE / "data" / size / "shuttle"), "-o", str(HERE / f"{name}.jsonl")])
    ok &= step(f"Grade {name}.jsonl", [PY, str(HERE / "check.py"), "shuttle", size, str(HERE / f"{name}.jsonl")])
print("\nALL PASSED" if ok else "\nSOMETHING FAILED (see above)")
sys.exit(0 if ok else 1)
