"""On-demand conditioning generator wrapping kit/preview.py and kit/compact.py.

Given a stored compact annotation JSON (outputs/annotations/<image_id>.json) and its
source image, deterministically generates any or all matched conditioning types A–J
without calling any external API.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parent.parent
KIT_DIR = REPO_ROOT / "kit"
PREVIEW_PY = KIT_DIR / "preview.py"
COMPACT_PY = KIT_DIR / "compact.py"

ALL_CONDITIONS = ("A", "B", "C", "D", "E", "F", "G", "H", "I", "J")

CONDITION_FILES = {
    "A": ("A.txt",),
    "B": ("B.json",),
    "C": ("C.json",),
    "D": ("D.json",),
    "E": ("E.json", "E.png"),
    "F": ("F.json", "F.png"),
    "G": ("G.json", "G.png"),
    "H": ("H.json", "H.png"),
    "I": ("I.json",),
    "J": ("J.json", "J.png"),
}


def expand_annotation(
    annotation_path: Path | str,
    image_path: Path | str,
    out_scene_path: Path | str,
) -> dict:
    """Expand a compact Astra JSON to full scene.json without rendering PNGs."""
    annotation_path = Path(annotation_path).resolve()
    image_path = Path(image_path).resolve()
    out_scene_path = Path(out_scene_path).resolve()
    out_scene_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-B",
        str(COMPACT_PY),
        str(annotation_path),
        "--image",
        str(image_path),
        "--out",
        str(out_scene_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"compact.py failed (exit {proc.returncode}): {proc.stderr or proc.stdout}")
    return json.loads(out_scene_path.read_text(encoding="utf-8"))


def generate_conditioning(
    annotation_path: Path | str,
    image_path: Path | str,
    out_dir: Path | str,
    conditions: Iterable[str] | None = None,
    overlay: bool = False,
    flat_depth: bool = False,
    mono_wire: bool = False,
    boxes: str = "observed",
    grid: bool = False,
    seed: int | None = None,
    strict: bool = True,
    prune_unrequested: bool = False,
) -> dict:
    """Generate matched conditioning inputs (A–J) on demand from a stored JSON annotation.

    Args:
        annotation_path: Path to compact (or expanded) annotation JSON.
        image_path: Path to original source image.
        out_dir: Output directory for rendered review & conditions/.
        conditions: Subset of ['A'..'J'] to return (None = all 10).
        overlay: Save E–H & J overlays on the photo and enable overlay default in viewer.
        flat_depth: Disable depth tinting on F/H while preserving depth testing.
        mono_wire: Monochrome wireframes for E/F (omits colour key).
        boxes: 'observed' (independent 2D boxes) or 'projected' (clipped 3D projections).
        grid: Add ground grid to F/H/J (requires camera height).
        seed: Optional integer palette seed for binding colours.
        strict: Pass --strict to preview.py (exit 1 for review flags, 2 for invalid JSON).
        prune_unrequested: If True and `conditions` is a subset, remove unrequested files in conditions/.

    Returns:
        Dict with paths to requested condition files, scene.json, checks.json, viewers, and exit_code.
    """
    annotation_path = Path(annotation_path).resolve()
    image_path = Path(image_path).resolve()
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    selected = tuple(c.upper() for c in (conditions if conditions is not None else ALL_CONDITIONS))
    invalid = [c for c in selected if c not in ALL_CONDITIONS]
    if invalid:
        raise ValueError(f"Unknown condition ID(s): {invalid}. Valid: {ALL_CONDITIONS}")

    cmd = [
        sys.executable,
        "-B",
        str(PREVIEW_PY),
        str(annotation_path),
        "--image",
        str(image_path),
        "--out",
        str(out_dir),
        "--boxes",
        boxes,
    ]
    if overlay:
        cmd.append("--overlay")
    if flat_depth:
        cmd.append("--flat-depth")
    if mono_wire:
        cmd.append("--mono-wire")
    if grid:
        cmd.append("--grid")
    if seed is not None:
        cmd.extend(["--seed", str(seed)])
    if strict:
        cmd.append("--strict")

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode == 2:
        raise RuntimeError(f"preview.py rejected annotation (exit 2): {proc.stderr or proc.stdout}")

    cond_dir = out_dir / "conditions"
    if prune_unrequested and conditions is not None and cond_dir.exists():
        keep_names = {fname for cid in selected for fname in CONDITION_FILES[cid]}
        for p in cond_dir.iterdir():
            if p.is_file() and p.name not in keep_names:
                p.unlink()

    cond_map = {}
    for cid in selected:
        paths = [cond_dir / fname for fname in CONDITION_FILES[cid] if (cond_dir / fname).exists()]
        cond_map[cid] = paths

    checks_path = out_dir / "checks.json"
    warnings = []
    if checks_path.exists():
        warnings = json.loads(checks_path.read_text(encoding="utf-8")).get("warnings", [])

    return {
        "exit_code": proc.returncode,
        "warnings_count": len(warnings),
        "out_dir": out_dir,
        "scene_json": out_dir / "scene.json",
        "checks_json": checks_path,
        "projection_png": out_dir / "projection.png",
        "viewer_html": out_dir / "index.html",
        "model_inputs_html": out_dir / "model-inputs.html",
        "conditions": cond_map,
    }
