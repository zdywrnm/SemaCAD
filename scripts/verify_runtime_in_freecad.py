from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from semacad_freecad.runtime import verify_runtime

matrix = verify_runtime()
print("SEMACAD_RUNTIME_OK " + " ".join(f"{key}={value}" for key, value in sorted(matrix.items())))
