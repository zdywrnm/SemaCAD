from __future__ import annotations

import argparse
from pathlib import Path
import resource

from semacad_freecad.shadow import run_fd_request, run_request


def apply_resource_limits(cpu_seconds: int, memory_mb: int, file_mb: int) -> None:
    def set_soft_limit(name: int, requested: int) -> None:
        _, hard = resource.getrlimit(name)
        soft = requested if hard == resource.RLIM_INFINITY else min(requested, hard)
        resource.setrlimit(name, (soft, hard))

    set_soft_limit(resource.RLIMIT_CPU, cpu_seconds)
    address_space = memory_mb * 1024 * 1024
    if hasattr(resource, "RLIMIT_RSS"):
        try:
            set_soft_limit(resource.RLIMIT_RSS, address_space)
        except (OSError, ValueError):
            pass
    try:
        set_soft_limit(resource.RLIMIT_AS, address_space)
    except (OSError, ValueError):
        # FreeCAD may already reserve more virtual address space during native
        # startup. RSS remains bounded here; a pre-load hard limit remains a
        # release-gate requirement for the native helper launcher.
        pass
    file_size = file_mb * 1024 * 1024
    set_soft_limit(resource.RLIMIT_FSIZE, file_size)


def main() -> int:
    parser = argparse.ArgumentParser(description="semaCAD isolated shadow worker")
    parser.add_argument("--request", type=Path)
    parser.add_argument("--response", type=Path)
    parser.add_argument("--request-fd", type=int)
    parser.add_argument("--base-fd", type=int)
    parser.add_argument("--preview-fd", type=int)
    parser.add_argument("--response-fd", type=int)
    parser.add_argument("--cpu-seconds", type=int, default=30)
    parser.add_argument("--memory-mb", type=int, default=4096)
    parser.add_argument("--file-mb", type=int, default=512)
    args = parser.parse_args()
    apply_resource_limits(args.cpu_seconds, args.memory_mb, args.file_mb)
    fd_values = (args.request_fd, args.base_fd, args.preview_fd, args.response_fd)
    if all(value is not None for value in fd_values):
        return run_fd_request(*fd_values)
    if args.request is not None and args.response is not None and all(value is None for value in fd_values):
        return run_request(args.request, args.response)
    parser.error("use either --request/--response or all four inherited FD arguments")


if __name__ == "__main__":
    raise SystemExit(main())
