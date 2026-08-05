#!/usr/bin/env python3
"""Sign every Mach-O in a macOS application bundle from the inside out."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import time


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
HELPER_RUNTIME_DIRECTORIES = ("lib", "Mod", "Ext", "share")
RUNTIME_PROCESS_BUNDLE = Path("Contents/Resources/bin")
TIMESTAMP_RETRY_FRAGMENTS = (
    "A timestamp was expected but was not found",
    "The timestamp service is not available",
)
TIMESTAMP_ATTEMPTS = 4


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
    attempts = TIMESTAMP_ATTEMPTS if timestamp else 1
    for attempt in range(attempts):
        completed = subprocess.run(command, text=True, capture_output=True, check=False)
        if completed.returncode == 0:
            return
        detail = completed.stderr.strip() or completed.stdout.strip()
        retryable_timestamp_failure = timestamp and any(
            fragment in detail for fragment in TIMESTAMP_RETRY_FRAGMENTS
        )
        if retryable_timestamp_failure and attempt + 1 < attempts:
            delay = 2**attempt
            print(
                f"codesign timestamp retry {attempt + 2}/{attempts} for {target}",
                file=sys.stderr,
            )
            time.sleep(delay)
            continue
        raise RuntimeError(f"codesign failed for {target}: {detail}")


def macho_signature_is_reusable(
    target: Path,
    identity: str,
    *,
    hardened_runtime: bool,
    timestamp: bool,
) -> bool:
    """Return true only for a fully verified signature matching this pass.

    This lets a long Developer ID pass resume after a transient timestamp
    outage. Bundle resource seals and entitlement-bearing executables are
    deliberately handled separately and are never skipped by this helper.
    """
    verified = subprocess.run(
        ["/usr/bin/codesign", "--verify", "--strict", str(target)],
        text=True,
        capture_output=True,
        check=False,
    )
    if verified.returncode != 0:
        return False
    details = subprocess.run(
        ["/usr/bin/codesign", "-dv", "--verbose=4", str(target)],
        text=True,
        capture_output=True,
        check=False,
    )
    if details.returncode != 0:
        return False
    rendered = f"{details.stdout}\n{details.stderr}"
    if identity != "-" and f"Authority={identity}" not in rendered:
        return False
    if hardened_runtime and "Runtime Version=" not in rendered:
        return False
    if timestamp and ("Timestamp=" not in rendered or "Timestamp=none" in rendered):
        return False
    return True


def nested_bundles(app: Path) -> list[Path]:
    suffixes = {".app", ".appex", ".framework", ".plugin", ".xpc"}
    bundles = [
        path
        for path in app.rglob("*")
        if path.is_dir() and path != app and path.suffix.lower() in suffixes
    ]
    return sorted(bundles, key=lambda path: len(path.parts), reverse=True)


def runtime_process_bundle(app: Path) -> Path:
    """Return the validated pseudo-bundle used by the exec'd CAD process.

    The upstream launcher execs ``Resources/bin/freecad``. Its adjacent
    ``Info.plist`` gives that process a stable semaCAD identity for Sparkle,
    which also makes codesign treat the entire ``bin`` directory as a bundle.
    It must therefore be sealed only after every Mach-O inside it is final.
    """
    bundle = app / RUNTIME_PROCESS_BUNDLE
    info_plist = bundle / "Info.plist"
    executable = bundle / "freecad"
    if not bundle.is_dir() or not info_plist.is_file():
        raise ValueError(f"runtime process bundle metadata is missing: {bundle}")
    if not is_macho(executable):
        raise ValueError(f"runtime process executable is missing: {executable}")
    return bundle


def unique_machos(app: Path) -> list[Path]:
    """Return one path per inode, deepest first.

    Upstream application bundles may contain internal hard links. Signing an
    inode twice is unnecessary and can produce avoidable signature churn; each
    enclosing bundle is still signed separately below.
    """
    candidates = sorted(
        (path for path in app.rglob("*") if is_macho(path)),
        key=lambda path: len(path.parts),
        reverse=True,
    )
    result: list[Path] = []
    seen: set[tuple[int, int]] = set()
    for path in candidates:
        stat = path.stat()
        identity = (stat.st_dev, stat.st_ino)
        if identity in seen:
            continue
        seen.add(identity)
        result.append(path)
    return result


def rebuild_helper_runtime_view(app: Path, helper_bundle: Path) -> None:
    """Create an APFS-cloned runtime prefix after inner code is signed.

    App Sandbox can hang while loading a Mach-O inode hard-linked into two code
    bundles even when codesign accepts both resource envelopes. APFS clonefile
    gives every helper file an independent inode and identical signed bytes,
    while sharing storage blocks copy-on-write. The helper and outer resource
    seals are applied only after this function returns.
    """
    resources = app / "Contents" / "Resources"
    helper_contents = helper_bundle / "Contents"
    if helper_bundle.parent != app / "Contents" / "Helpers":
        raise ValueError("helper bundle is outside the expected application location")
    if not helper_contents.is_dir():
        raise ValueError(f"helper bundle Contents is missing: {helper_contents}")
    for name in HELPER_RUNTIME_DIRECTORIES:
        source = resources / name
        target = helper_contents / name
        if not source.is_dir():
            raise ValueError(f"runtime directory is missing: {source}")
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)
        completed = subprocess.run(
            ["/bin/cp", "-cR", str(source), str(target)],
            text=True,
            capture_output=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"APFS clone failed for {source}: "
                f"{completed.stderr.strip() or completed.stdout.strip()}"
            )


def make_runtime_resources_read_only(app: Path, helper_bundle: Path) -> None:
    """Remove write bits from embedded Python/runtime trees before sealing.

    The embedded interpreter ignores environment flags during its earliest
    imports. A signed distribution must therefore enforce immutability at the
    filesystem boundary instead of relying only on PYTHONDONTWRITEBYTECODE.
    """
    roots = [app / "Contents" / "Resources"]
    helper_contents = helper_bundle / "Contents"
    roots.extend(helper_contents / name for name in HELPER_RUNTIME_DIRECTORIES)
    for root in roots:
        if not root.is_dir():
            raise ValueError(f"runtime resource directory is missing: {root}")
        paths = sorted(
            (path for path in root.rglob("*") if not path.is_symlink()),
            key=lambda path: len(path.parts),
            reverse=True,
        )
        for path in [*paths, root]:
            path.chmod(path.stat().st_mode & ~0o222)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("--identity", default="-")
    parser.add_argument("--main-entitlements", type=Path)
    parser.add_argument("--helper-entitlements", type=Path)
    parser.add_argument("--helper-name", default="semacad-shadow-worker")
    parser.add_argument("--helper-bundle-name", default="SemaCADShadowWorker.app")
    parser.add_argument("--hardened-runtime", action="store_true")
    parser.add_argument("--timestamp", action="store_true")
    parser.add_argument("--release", action="store_true")
    arguments = parser.parse_args()

    app = arguments.app.resolve()
    if app.suffix != ".app" or not app.is_dir():
        parser.error(f"not an application bundle: {app}")
    if arguments.release and arguments.identity == "-":
        parser.error("release signing requires a Developer ID identity")

    helper_bundle = app / "Contents" / "Helpers" / arguments.helper_bundle_name
    if not helper_bundle.is_dir():
        parser.error(f"helper bundle is missing: {helper_bundle}")
    runtime_bundle = runtime_process_bundle(app)

    # Remove a view left by a previous signing pass. All source Mach-O and
    # nested bundles must be signed before the cloned view is recreated.
    helper_contents = helper_bundle / "Contents"
    for name in HELPER_RUNTIME_DIRECTORIES:
        target = helper_contents / name
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)

    machos = unique_machos(app)
    hardened_runtime = arguments.release or arguments.hardened_runtime
    timestamp = arguments.release or arguments.timestamp
    for path in machos:
        entitlements = None
        if (
            arguments.helper_entitlements is not None
            and path.name == arguments.helper_name
        ):
            entitlements = arguments.helper_entitlements
        if entitlements is None and macho_signature_is_reusable(
            path,
            arguments.identity,
            hardened_runtime=hardened_runtime,
            timestamp=timestamp,
        ):
            continue
        run_codesign(
            path,
            arguments.identity,
            hardened_runtime=hardened_runtime,
            timestamp=timestamp,
            entitlements=entitlements,
            identifier=("com.semacad.desktop.shadow-worker" if entitlements is not None else None),
        )

    for bundle in nested_bundles(app):
        if bundle == helper_bundle:
            continue
        run_codesign(
            bundle,
            arguments.identity,
            hardened_runtime=hardened_runtime,
            timestamp=timestamp,
        )

    # Signing Resources/bin/freecad directly causes codesign to seal its
    # adjacent pseudo-bundle. Other bin tools are signed later in the generic
    # Mach-O pass and would invalidate that seal. Re-seal the complete runtime
    # bundle only after all of its children and all nested bundles are final.
    run_codesign(
        runtime_bundle,
        arguments.identity,
        hardened_runtime=hardened_runtime,
        timestamp=timestamp,
    )

    rebuild_helper_runtime_view(app, helper_bundle)
    make_runtime_resources_read_only(app, helper_bundle)
    run_codesign(
        helper_bundle,
        arguments.identity,
        hardened_runtime=hardened_runtime,
        timestamp=timestamp,
        entitlements=arguments.helper_entitlements,
        identifier="com.semacad.desktop.shadow-worker",
    )

    run_codesign(
        app,
        arguments.identity,
        hardened_runtime=hardened_runtime,
        timestamp=timestamp,
        entitlements=arguments.main_entitlements,
    )
    subprocess.run(
        [
            "/usr/bin/codesign",
            "--verify",
            "--strict",
            "--verbose=2",
            str(runtime_bundle),
        ],
        check=True,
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
