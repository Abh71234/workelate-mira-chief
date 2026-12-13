"""Measure one full run: wall time and peak memory of a fresh solver process (load + answer + write).
   python bench.py 1000 solve.py        (run from anywhere; Windows, macOS and Linux)"""
import subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def peak_mib(proc):
    """Peak memory of the finished child process, in MiB, or None if this OS can't report it."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        c = PMC(); c.cb = ctypes.sizeof(PMC)
        try:
            ok = ctypes.WinDLL("psapi").GetProcessMemoryInfo(wintypes.HANDLE(int(proc._handle)), ctypes.byref(c), c.cb)
        except Exception:
            return None
        return c.PeakWorkingSetSize / 2**20 if ok else None
    import resource
    kib = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return kib / (2**20 if sys.platform == "darwin" else 1024)      # macOS reports bytes, Linux KiB


def main():
    size, solver = sys.argv[1], sys.argv[2]
    out = HERE / f"bench_{size}.jsonl"
    t0 = time.perf_counter()
    with open(out, "w", encoding="utf-8") as f:
        p = subprocess.Popen([sys.executable, str(HERE / solver), str(HERE / "data" / size / "shuttle")], stdout=f)
        p.wait()
    wall = time.perf_counter() - t0
    mem = peak_mib(p)
    print(f"{solver} size={size} total_seconds={wall:.2f} peak_MiB={'not measured' if mem is None else f'{mem:.0f}'}")
    r = subprocess.run([sys.executable, str(HERE / "check.py"), "shuttle", size, str(out)], capture_output=True, text=True)
    print("  checker:", " | ".join(r.stdout.strip().splitlines()[-2:]))
    out.unlink()


if __name__ == "__main__":
    main()
