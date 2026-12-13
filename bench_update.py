"""Time to refresh all answers after ONE changed record vs a full re-run (R-O4), plus duplicate replay (R-O3)."""
import sys, time, json, copy
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from solve import Engine
for size in ("1000", "10000"):
    e = Engine.from_folder(HERE / "data" / size / "shuttle")
    t0 = time.perf_counter(); before = {r["q"]: r for r in e.run()}; cold = time.perf_counter() - t0
    # change: a newer approved sheet for Mira's trip moves the gate to 9 (a real-looking update)
    mira = next(q for q in e.questions if q["login"].lower() == "mira.sen@tamarind.example" and q["at"].startswith("2026-12-14T09:00"))
    trip = e.answer(mira)["passage"]["trip"]
    base = next(d for d in e.tables["dispatch"].values() if d["trip"] == trip and d["kind"] == "sheet" and d["status"] == "approved" and d["org"] == mira["org"])
    new = dict(base, id="xupdate0001", revision=99, gate=9, at="2026-12-14T08:58+05:30")
    t0 = time.perf_counter(); dirty = e.ingest("dispatch", new)
    after = {r["q"]: r for r in e.run()}; upd = time.perf_counter() - t0
    changed = [k for k in after if after[k] != before[k]]
    # replay duplicate: no work, no change
    t0 = time.perf_counter(); d2 = e.ingest("dispatch", copy.deepcopy(new)); again = {r["q"]: r for r in e.run()}; dup = time.perf_counter() - t0
    # equivalence with a full rebuild
    full = Engine.from_folder(HERE / "data" / size / "shuttle"); full.ingest("dispatch", new)
    assert {r["q"]: r for r in full.run()} == after, "incremental != full rerun"
    assert again == after and d2 == set()
    print(f"size={size} cold_full_run={cold:.2f}s update+refresh={upd*1000:.1f}ms ({cold/upd:.0f}x faster) "
          f"invalidated={len(dirty)} answers_changed={len(changed)} duplicate_replay={dup*1000:.1f}ms equivalent_to_full_rerun=True")
