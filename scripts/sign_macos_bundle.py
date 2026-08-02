#!/usr/bin/env python3
"""Sign every Mach-O in a macOS application bundle from the inside out."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys


MACHO_MAGICS = {
    b"\xfe\xed\xfa\xce",  # MH_MAGIC
    b"\xce\xfa\xed\xfe",  # MH_CIGAM
    b"\xfe\xed\xfa\xcf",  # MH_MAGIC_64
    b"\xcf\xfa\xed\xfe",  # MH_CIGAM_64
    b"\xca\xfe\xba\xbe",  # FAT_MAGIC
    b"\xbe\xba\xfe\xca",  # FAT_CIGAM
    b"\xca\xfe\xba\xbf",  # FAT_MAGIC_64
    b"\xbf\xba\xfe\xca",  # FAT_CIGAM_64
}


def is_macho(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with path.open("rb") as stream:
            return stream.read(4) in MACHO_MAGICS
    except OSError:
        return False


def run_codesign(
    target: Path,
    identity: str,
    *,
    hardened_runtime: bool,
    timestamp: bool,
    entitlements: Path | None = None,
    identifier: str | None = None,
) -> None:
    command = ["/usr/bin/codesign", "--force", "--sign", identity]
    if hardened_runtime:
        command.extend(["--options", "runtime"])
    if timestamp:
        command.append("--timestamp")
    if entitlements is not None:
        command.extend(["--entitlements", str(entitlements)])
    if identifier is not None:
        command.extend(["--identifier", identifier])
    command.append(str(target))
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(
            f"codesign failed for {target}: {completed.stderr.strip() or completed.stdout.strip()}"
        )


def nested_bundles(app: Path) -> list[Path]:
    suffixes = {".app", ".appex", ".framework", ".plugin", ".xpc"}
    bundles = [
        path
        for path in app.rglob("*")
        if path.is_dir() and path != app and path.suffix.lower() in suffixes
    ]
    return sorted(bundles, key=lambda path: len(path.parts), reverse=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("--identity", default="-")
    parser.add_argument("--main-entitlements", type=Path)
    parser.add_argument("--helper-entitlements", type=Path)
    parser.add_argument("--helper-name", default="semacad-shadow-worker")
    parser.add_argument("--release", action="store_true")
    arguments = parser.parse_args()

    app = arguments.app.resolve()
    if app.suffix != ".app" or not app.is_dir():
        parser.error(f"not an application bundle: {app}")
    if arguments.release and arguments.identity == "-":
        parser.error("release signing requires a Developer ID identity")

    machos = sorted(
        (path for path in app.rglob("*") if is_macho(path)),
        key=lambda path: len(path.parts),
        reverse=True,
    )
    main_executable = app / "Contents" / "MacOS" / "FreeCAD"
    for path in machos:
        entitlements = None
        if (
            arguments.helper_entitlements is not None
            and path.name == arguments.helper_name
        ):
            entitlements = arguments.helper_entitlements
        run_codesign(
            path,
            arguments.identity,
            hardened_runtime=arguments.release,
            timestamp=arguments.release,
            entitlements=entitlements,
            identifier=("com.semacad.desktop.shadow-worker" if entitlements is not None else None),
        )

    for bundle in nested_bundles(app):
        run_codesign(
            bundle,
            arguments.identity,
            hardened_runtime=arguments.release,
            timestamp=arguments.release,
        )

    run_codesign(
        app,
        arguments.identity,
        hardened_runtime=arguments.release,
        timestamp=arguments.release,
        entitlements=arguments.main_entitlements,
    )
    subprocess.run(
        [
            "/usr/bin/codesign",
            "--verify",
            "--deep",
            "--strict",
            "--verbose=2",
            str(app),
        ],
        check=True,
    )
    print(f"SIGNED_MACHO_COUNT={len(machos)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
