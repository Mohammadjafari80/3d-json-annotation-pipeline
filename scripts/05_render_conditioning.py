"""On-demand CLI to generate any or all A–J conditioning inputs from stored JSON annotations.

Examples:
  # Render all A–J conditions + overlays for one image_id from the dataset:
  python scripts/05_render_conditioning.py --image-id blip3o60k__dalle3__1004 --overlay

  # Render only conditions A, C, F, H (pruning others) with flat depth:
  python scripts/05_render_conditioning.py --image-id blip3o60k__dalle3__1004 --conditions A C F H --flat-depth --prune

  # Render directly from any annotation JSON + image path:
  python scripts/05_render_conditioning.py --annotation path/to/answer.json --image path/to/img.jpg --out path/to/out

  # Render for all stored annotations in outputs/annotations/:
  python scripts/05_render_conditioning.py --all --workers 4
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
from src.conditioning import ALL_CONDITIONS, expand_annotation, generate_conditioning


def find_image_for_id(image_id: str, images_dir: Path, manifest_path: Path) -> Path:
    if manifest_path.exists():
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("image_id") == image_id:
                p = images_dir / rec["file"]
                if p.exists():
                    return p
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        cand = images_dir / f"{image_id}{ext}"
        if cand.exists():
            return cand
    raise FileNotFoundError(f"Could not find source image for '{image_id}' in {images_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate A–J conditioning inputs on demand.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--image-id", help="Image ID matching outputs/annotations/<image_id>.json.")
    mode.add_argument("--annotation", type=Path, help="Explicit path to a compact/expanded annotation JSON.")
    mode.add_argument("--all", action="store_true", help="Render for every JSON in --annotations-dir.")

    parser.add_argument("--image", type=Path, help="Explicit source image path (used with --annotation).")
    parser.add_argument("--out", type=Path, help="Explicit output dir (used with --annotation or --image-id).")
    parser.add_argument("--manifest", type=Path, default=REPO_ROOT / "data/manifest.jsonl")
    parser.add_argument("--images-dir", type=Path, default=REPO_ROOT / "data/images")
    parser.add_argument("--annotations-dir", type=Path, default=REPO_ROOT / "outputs/annotations")
    parser.add_argument("--rendered-dir", type=Path, default=REPO_ROOT / "outputs/rendered")

    parser.add_argument("--conditions", nargs="+", choices=ALL_CONDITIONS, default=None, help="Subset of A–J (default: all).")
    parser.add_argument("--json-only", action="store_true", help="Only expand to scene.json without rendering PNGs.")
    parser.add_argument("--overlay", action="store_true", help="Also save E–H & J photo overlays.")
    parser.add_argument("--flat-depth", action="store_true", help="Disable depth tinting on F/H.")
    parser.add_argument("--mono-wire", action="store_true", help="Use monochrome wireframes on E/F.")
    parser.add_argument("--boxes", default="observed", choices=["observed", "projected"])
    parser.add_argument("--grid", action="store_true", help="Draw ground grid on F/H/J.")
    parser.add_argument("--seed", type=int, default=None, help="Palette seed.")
    parser.add_argument("--prune", action="store_true", help="Remove unrequested condition files when --conditions is set.")
    parser.add_argument("--workers", type=int, default=4, help="Parallel workers when using --all.")
    args = parser.parse_args()

    def process_one(ann_path: Path, img_path: Path, out_dir: Path) -> str:
        if args.json_only:
            out_scene = out_dir / "scene.json"
            expand_annotation(ann_path, img_path, out_scene)
            return f"[ok] {ann_path.stem} -> {out_scene}"
        res = generate_conditioning(
            annotation_path=ann_path,
            image_path=img_path,
            out_dir=out_dir,
            conditions=args.conditions,
            overlay=args.overlay,
            flat_depth=args.flat_depth,
            mono_wire=args.mono_wire,
            boxes=args.boxes,
            grid=args.grid,
            seed=args.seed,
            prune_unrequested=args.prune,
        )
        return (
            f"[exit={res['exit_code']}] {ann_path.stem} | warnings={res['warnings_count']} | "
            f"conditions={list(res['conditions'].keys())} -> {res['out_dir']}"
        )

    if args.annotation:
        if not args.image:
            parser.error("--image is required when using --annotation")
        out_dir = args.out or (args.rendered_dir / args.annotation.stem)
        print(process_one(args.annotation, args.image, out_dir))
        return

    if args.image_id:
        ann_path = args.annotations_dir / f"{args.image_id}.json"
        if not ann_path.exists():
            print(f"ERROR: Annotation not found: {ann_path}", file=sys.stderr)
            sys.exit(1)
        img_path = args.image or find_image_for_id(args.image_id, args.images_dir, args.manifest)
        out_dir = args.out or (args.rendered_dir / args.image_id)
        print(process_one(ann_path, img_path, out_dir))
        return

    # --all
    ann_files = sorted(args.annotations_dir.glob("*.json"))
    if not ann_files:
        print(f"No annotation JSONs found in {args.annotations_dir}", file=sys.stderr)
        sys.exit(1)

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {}
        for ann in ann_files:
            img = find_image_for_id(ann.stem, args.images_dir, args.manifest)
            out_dir = args.rendered_dir / ann.stem
            futs[ex.submit(process_one, ann, img, out_dir)] = ann.stem
        for fut in as_completed(futs):
            print(fut.result())


if __name__ == "__main__":
    main()
