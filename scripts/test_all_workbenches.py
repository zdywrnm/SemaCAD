#!/usr/bin/env python3
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile


def run_one(command: list[str], environment: dict[str, str], timeout: int) -> str:
    process = subprocess.Popen(
        command,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        output, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            output, _ = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()
        raise RuntimeError(f"timed out after {timeout}s\n{output}")
    if process.returncode != 0:
        raise RuntimeError(f"exited with {process.returncode}\n{output}")
    return output


def command_for(executable: Path, test_script: Path, state: Path) -> list[str]:
    return [
        str(executable),
        "--safe-mode",
        "--user-cfg",
        str(state / "user.cfg"),
        "--system-cfg",
        str(state / "system.cfg"),
        str(test_script),
    ]


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("usage: test_all_workbenches.py APP TEST_SCRIPT")
    app = Path(sys.argv[1]).resolve()
    test_script = Path(sys.argv[2]).resolve()
    executable = app / "Contents" / "Resources" / "bin" / "freecad"
    base_environment = os.environ.copy()
    base_environment.pop("QT_QPA_PLATFORM", None)
    base_environment["PYTHONNOUSERSITE"] = "1"
    base_environment["PYTHONDONTWRITEBYTECODE"] = "1"

    with tempfile.TemporaryDirectory(prefix="semacad-workbenches-") as directory:
        root = Path(directory)
        list_state = root / "list"
        list_state.mkdir()
        listing = run_one(
            command_for(executable, test_script, list_state), base_environment, 30
        )
        match = re.search(r"^SEMACAD_WORKBENCH_LIST=(.+)$", listing, re.MULTILINE)
        if match is None:
            raise RuntimeError(f"workbench discovery did not return a list\n{listing}")
        names = json.loads(match.group(1))
        if not isinstance(names, list) or len(names) < 15:
            raise RuntimeError(f"unexpected workbench list: {names!r}")
        if os.environ.get("SEMACAD_WORKBENCH_LIST_ONLY") == "1":
            print("SEMACAD_WORKBENCH_LIST=" + json.dumps(names), flush=True)
            return 0
        only = os.environ.get("SEMACAD_WORKBENCH_ONLY")
        if only:
            if only not in names:
                raise RuntimeError(f"requested workbench is unavailable: {only}")
            names = [only]

        failures: list[str] = []
        for index, name in enumerate(names):
            state = root / f"workbench-{index:02d}"
            state.mkdir()
            environment = base_environment.copy()
            environment["SEMACAD_WORKBENCH_TARGET"] = name
            try:
                output = run_one(
                    command_for(executable, test_script, state), environment, 90
                )
                if f"WORKBENCH_OK={name}" not in output:
                    raise RuntimeError(f"missing success sentinel\n{output}")
                print(f"WORKBENCH_OK={name}", flush=True)
            except Exception as error:
                failures.append(f"{name}: {error}")
                print(f"WORKBENCH_FAILED={name}", flush=True)
        if failures:
            raise RuntimeError("\n\n".join(failures))
        print(f"SEMACAD_ALL_WORKBENCHES_OK={len(names)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
