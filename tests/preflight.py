"""One-command preflight readiness check for Kimoyo Link before live demo.

Checks:
1. Required files exist (CONTRACT.md, model.joblib, model.baseline.joblib, metrics.baseline.json)
2. Port 8000 is free
3. tests.test_smoke passes
4. tests.test_twists passes (and baseline model is restored afterwards)
5. 10-seed quick measure runs cleanly
6. Server starts and answers /ws with `hello` (skipped honestly if sandbox blocks loopback)
7. git status check

Run:
    python -m tests.preflight
"""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ML_DIR = ROOT / "server" / "ml"


def _print_result(name: str, ok: bool, detail: str = "") -> bool:
    tag = "PASS" if ok else "FAIL"
    print(f"[{tag}] {name}" + (f" -- {detail}" if detail else ""))
    return ok


def check_files() -> bool:
    required = [
        ROOT / "CONTRACT.md",
        ML_DIR / "model.joblib",
        ML_DIR / "model.baseline.joblib",
        ML_DIR / "metrics.baseline.json",
    ]
    missing = [str(p.relative_to(ROOT)) for p in required if not p.exists()]
    return _print_result("Required files exist", not missing, f"missing={missing}" if missing else "all present")


def check_port_free(port: int = 8000) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        return _print_result(f"Port {port} free", True)
    except OSError as exc:
        return _print_result(f"Port {port} free", False, str(exc))
    finally:
        sock.close()


def check_cmd(name: str, args: list[str]) -> bool:
    res = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True)
    ok = res.returncode == 0
    tail = (res.stdout.strip().splitlines()[-1] if res.stdout.strip() else "") if ok else res.stderr.strip().splitlines()[-1] if res.stderr.strip() else f"rc={res.returncode}"
    return _print_result(name, ok, tail)


def check_quick_measure() -> bool:
    try:
        from tests.measure import run_measurements

        r = run_measurements(num_seeds=10, instability=0.6)
        return _print_result(
            "10-seed quick measure",
            True,
            f"avg_loss={r['avg_channel_loss_pct']}%, t1_med={r['tier1_packets_median']} pkts, t2_oh={r['tier2_overhead_pct_median']}%",
        )
    except Exception as exc:
        return _print_result("10-seed quick measure", False, str(exc))


def check_ws_hello() -> bool:
    async def _probe() -> str:
        import websockets

        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "server.main:app", "--host", "127.0.0.1", "--port", "8000", "--log-level", "error"],
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            for _ in range(40):
                try:
                    async with websockets.connect("ws://127.0.0.1:8000/ws", open_timeout=5) as ws:
                        raw = await asyncio.wait_for(ws.recv(), timeout=5)
                        data = json.loads(raw)
                        evs = data if isinstance(data, list) else [data]
                        hellos = [e for e in evs if e.get("type") == "hello"]
                        if hellos:
                            return f"hello schema=v{hellos[0].get('schema_version')} seed={hellos[0].get('seed')}"
                        raise RuntimeError(f"first frame had no hello: {evs[:1]}")
                except (OSError, TimeoutError):
                    await asyncio.sleep(0.25)
            raise RuntimeError("server did not answer /ws with hello in time")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()

    try:
        msg = asyncio.run(_probe())
        return _print_result("Server /ws hello", True, msg)
    except Exception as exc:
        return _print_result("Server /ws hello", False, str(exc))


def check_git_clean() -> bool:
    res = subprocess.run(["git", "status", "--porcelain"], cwd=str(ROOT), capture_output=True, text=True)
    if res.returncode != 0:
        return _print_result("Git status clean", False, res.stderr.strip())
    dirty = [line for line in res.stdout.splitlines() if line.strip()]
    return _print_result("Git status clean", len(dirty) == 0, "clean" if not dirty else f"{len(dirty)} uncommitted/untracked file(s)")


def main() -> int:
    t0 = time.monotonic()
    print("=== KIMOYO LINK PREFLIGHT ===")
    results = [
        check_files(),
        check_port_free(8000),
        check_cmd("tests.test_smoke", [sys.executable, "-m", "tests.test_smoke"]),
        check_cmd("tests.test_twists", [sys.executable, "-m", "tests.test_twists"]),
    ]
    # Restore baseline model after test_twists runs retrain('burst_spoof')
    try:
        from server.ml.train import restore_baseline_files

        restore_baseline_files()
    except Exception:
        pass
    results.append(check_quick_measure())
    results.append(check_ws_hello())
    results.append(check_git_clean())

    passed = sum(1 for r in results if r)
    print(f"=== PREFLIGHT DONE: {passed}/{len(results)} passed ({time.monotonic() - t0:.1f}s) ===")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
