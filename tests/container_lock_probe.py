#!/usr/bin/env python3
"""Safe Linux lock probe for execution inside the collector container.

All files are created under a fresh temporary directory in /tmp. The probe
never uses the default database path or mounts the host data directory.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import collect_station_snapshot as collector  # noqa: E402

GATE_TIMEOUT_SECONDS = 15.0
WORKER_TIMEOUT_SECONDS = 30.0


def _write_json(path: Path, payload: dict) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(temp, path)


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _wait_for_file(path: Path, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.01)
    return path.exists()


def _wait_for_result_files(
    result_paths: list[Path],
    processes: list[subprocess.Popen],
    label: str,
) -> None:
    deadline = time.monotonic() + WORKER_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if all(path.exists() for path in result_paths):
            return
        for path, process in zip(result_paths, processes):
            if not path.exists() and process.poll() is not None:
                stdout, stderr = process.communicate(timeout=5)
                raise AssertionError(
                    f"{label}: worker exited without a result file "
                    f"(rc={process.returncode}, stdout={stdout!r}, stderr={stderr!r})"
                )
        time.sleep(0.02)
    raise AssertionError(f"{label}: timed out waiting for worker result files")


def _run_worker(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), *arguments],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=WORKER_TIMEOUT_SECONDS,
        check=False,
    )


def _worker_race(args: argparse.Namespace) -> int:
    if not _wait_for_file(args.gate, GATE_TIMEOUT_SECONDS):
        return 2
    try:
        lock = collector.collector_lock(args.lock_path, wait_seconds=0).acquire()
    except collector.CollectorLockError as exc:
        _write_json(
            args.result,
            {"pid": os.getpid(), "state": "contended", "error": str(exc)},
        )
        return 0
    try:
        _write_json(args.result, {"pid": os.getpid(), "state": "held"})
        if not _wait_for_file(args.release, WORKER_TIMEOUT_SECONDS):
            return 3
    finally:
        lock.release()
    return 0


def _worker_hold_kill(args: argparse.Namespace) -> int:
    lock = collector.collector_lock(args.lock_path, wait_seconds=0).acquire()
    try:
        args.ready.write_text(str(os.getpid()), encoding="utf-8")
        time.sleep(60)
    finally:
        lock.release()
    return 0


def _worker_acquire_once(args: argparse.Namespace) -> int:
    try:
        lock = collector.collector_lock(
            args.lock_path, wait_seconds=0
        ).acquire()
    except collector.CollectorLockError as exc:
        _write_json(
            args.result,
            {"pid": os.getpid(), "state": "contended", "error": str(exc)},
        )
        return 0
    try:
        _write_json(args.result, {"pid": os.getpid(), "state": "held"})
    finally:
        lock.release()
    return 0


def _expect_contention(lock_path: Path, holder_pid: int) -> None:
    try:
        held = collector.collector_lock(lock_path, wait_seconds=0).acquire()
    except collector.CollectorLockError as exc:
        message = str(exc)
        assert "Another collector process is already collecting" in message, message
        assert f"pid={holder_pid}" in message, message
        assert str(lock_path) in message, message
        return
    held.release()
    raise AssertionError("parent unexpectedly acquired the held lock")


def _run_probe() -> None:
    assert platform.system() == "Linux", platform.system()
    assert os.name == "posix", os.name
    import fcntl

    assert hasattr(fcntl, "flock")

    base = Path(tempfile.mkdtemp(prefix="collector-lock-probe-", dir="/tmp"))
    print(f"probe_temp_dir={base}")
    assert base.is_dir() and base.resolve().is_relative_to(Path("/tmp"))
    db_path = base / "station_inventory.sqlite"
    lock_path = collector.collector_lock_path(db_path)
    assert lock_path == (base / "station_inventory.sqlite.lock").resolve()
    assert not db_path.exists()
    print(f"lock_path={lock_path}")
    print(f"database_exists={db_path.exists()} (database is not opened)")

    processes: list[subprocess.Popen] = []
    try:
        # 1. Four processes race for the same lock; one holds it until released.
        gate = base / "race-gate"
        release = base / "race-release"
        result_paths = [base / f"race-{index}.json" for index in range(4)]
        for index, result_path in enumerate(result_paths):
            process = subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "race",
                    "--lock-path",
                    str(lock_path),
                    "--gate",
                    str(gate),
                    "--release",
                    str(release),
                    "--result",
                    str(result_path),
                ],
                cwd=PROJECT_ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            processes.append(process)
        time.sleep(0.1)
        gate.write_text("go", encoding="utf-8")
        _wait_for_result_files(result_paths, processes, "simultaneous race")
        results = [_read_json(path) for path in result_paths]
        held = [result for result in results if result["state"] == "held"]
        contended = [result for result in results if result["state"] == "contended"]
        assert len(held) == 1, results
        assert len(contended) == 3, results
        assert all("Another collector process is already collecting" in item["error"] for item in contended)
        holder_pid = held[0]["pid"]
        metadata = lock_path.read_bytes()
        assert f"pid={holder_pid}".encode() in metadata, metadata
        print(
            f"PASS simultaneous race: holder_pid={holder_pid}, "
            f"contended_pids={[item['pid'] for item in contended]}"
        )

        # 2. While the winner is still holding, the parent must be blocked.
        _expect_contention(lock_path, holder_pid)
        print("PASS parent contention while race winner holds the lock")

        # 3. Release the winner and confirm another process can acquire it.
        release.write_text("release", encoding="utf-8")
        for process in processes:
            stdout, stderr = process.communicate(timeout=WORKER_TIMEOUT_SECONDS)
            assert process.returncode == 0, (process.returncode, stdout, stderr)
        processes.clear()
        assert lock_path.is_file()

        reacquire_result = base / "reacquire.json"
        completed = _run_worker(
            [
                "acquire-once",
                "--lock-path",
                str(lock_path),
                "--result",
                str(reacquire_result),
            ]
        )
        assert completed.returncode == 0, (completed.stdout, completed.stderr)
        reacquired = _read_json(reacquire_result)
        assert reacquired["state"] == "held", reacquired
        print(
            f"PASS reacquired after release by new process pid={reacquired['pid']}"
        )

        # 4. The parent acquires the lock and blocks a new process.
        with collector.collector_lock(lock_path, wait_seconds=0) as held_lock:
            assert held_lock.acquired
            blocked_result = base / "blocked.json"
            completed = _run_worker(
                [
                    "acquire-once",
                    "--lock-path",
                    str(lock_path),
                    "--result",
                    str(blocked_result),
                ]
            )
            assert completed.returncode == 0, (completed.stdout, completed.stderr)
            blocked = _read_json(blocked_result)
            assert blocked["state"] == "contended", blocked
            print(
                f"PASS fresh process blocked while parent holds lock "
                f"(contended_pid={blocked['pid']})"
            )
        print("PASS parent released lock cleanly")

        # 5. A killed holder must release the OS lock immediately.
        ready = base / "kill-ready"
        holder = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "hold-kill",
                "--lock-path",
                str(lock_path),
                "--ready",
                str(ready),
            ],
            cwd=PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        processes.append(holder)
        deadline = time.monotonic() + WORKER_TIMEOUT_SECONDS
        while not ready.exists() and time.monotonic() < deadline:
            if holder.poll() is not None:
                stdout, stderr = holder.communicate(timeout=5)
                raise AssertionError(
                    f"kill worker exited early: rc={holder.returncode} "
                    f"stdout={stdout!r} stderr={stderr!r}"
                )
            time.sleep(0.02)
        assert ready.exists(), "kill worker did not signal readiness"
        killed_pid = int(ready.read_text(encoding="utf-8"))
        _expect_contention(lock_path, killed_pid)
        holder.kill()
        holder.communicate(timeout=10)
        processes.clear()
        assert holder.returncode is not None
        with collector.collector_lock(lock_path, wait_seconds=0) as recovered:
            assert recovered.acquired
        print(
            f"PASS lock released after SIGKILL (holder_pid={killed_pid}, "
            f"rc={holder.returncode}) and reacquired"
        )
        print("ALL CONTAINER LOCK PROBE CHECKS PASSED")
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        for path in sorted(base.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        base.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="mode", required=True)
    race = subparsers.add_parser("race")
    race.add_argument("--lock-path", type=Path, required=True)
    race.add_argument("--gate", type=Path, required=True)
    race.add_argument("--release", type=Path, required=True)
    race.add_argument("--result", type=Path, required=True)
    hold = subparsers.add_parser("hold-kill")
    hold.add_argument("--lock-path", type=Path, required=True)
    hold.add_argument("--ready", type=Path, required=True)
    once = subparsers.add_parser("acquire-once")
    once.add_argument("--lock-path", type=Path, required=True)
    once.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "race":
        return _worker_race(args)
    if args.mode == "hold-kill":
        return _worker_hold_kill(args)
    if args.mode == "acquire-once":
        return _worker_acquire_once(args)
    raise AssertionError(args.mode)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit(main())
    _run_probe()
