"""Download images and metadata from Hugging Face (MohammadJafari01/minit2i-sft-5k).

Saves images under data/images/<image_id>.<ext> and writes data/manifest.jsonl.
Supports resumable downloads and optional --limit / --offset / --parquet-shards.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import urllib.request
from pathlib import Path

from dotenv import load_dotenv
from huggingface_hub import HfApi, hf_hub_download
from PIL import Image
from tqdm import tqdm

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATASET = "MohammadJafari01/minit2i-sft-5k"


def safe_filename(image_id: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in image_id)


def fetch_via_datasets_server(
    dataset: str,
    split: str,
    offset: int,
    limit: int,
    images_dir: Path,
    manifest_path: Path,
) -> None:
    """Fast paginated fetch using Hugging Face datasets-server API (great for 1..5000 rows)."""
    images_dir.mkdir(parents=True, exist_ok=True)
    existing_ids: set[str] = set()
    if manifest_path.exists():
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                existing_ids.add(json.loads(line)["image_id"])

    batch_size = 100
    fetched = 0
    with open(manifest_path, "a", encoding="utf-8") as mf, tqdm(total=limit, desc="Downloading") as pbar:
        cur = offset
        while fetched < limit:
            length = min(batch_size, limit - fetched)
            url = (
                f"https://datasets-server.huggingface.co/rows"
                f"?dataset={dataset}&config=default&split={split}&offset={cur}&length={length}"
            )
            with urllib.request.urlopen(url) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            rows = payload.get("rows", [])
            if not rows:
                break

            for item in rows:
                row = item["row"]
                row_idx = item["row_idx"]
                image_id = row["image_id"]
                if image_id in existing_ids:
                    fetched += 1
                    pbar.update(1)
                    continue

                img_src = row["image"]["src"]
                ext = ".jpg" if ".jpg" in img_src.lower() or ".jpeg" in img_src.lower() else ".png"
                fname = f"{safe_filename(image_id)}{ext}"
                out_img = images_dir / fname
                if not out_img.exists():
                    urllib.request.urlretrieve(img_src, out_img)

                with Image.open(out_img) as im:
                    w, h = im.size

                record = {
                    "row_idx": row_idx,
                    "image_id": image_id,
                    "file": fname,
                    "width": w,
                    "height": h,
                    "category": row.get("category"),
                    "source": row.get("source"),
                    # Preserved for reference only — NEVER sent to Astra during annotation
                    "dataset_caption": row.get("caption"),
                }
                mf.write(json.dumps(record, ensure_ascii=False) + "\n")
                existing_ids.add(image_id)
                fetched += 1
                pbar.update(1)

            cur += len(rows)


def main() -> None:
    load_dotenv(REPO_ROOT / ".env")
    parser = argparse.ArgumentParser(description="Prepare minit2i-sft-5k images and manifest.jsonl.")
    parser.add_argument("--dataset", default=DEFAULT_DATASET, help="Hugging Face dataset repo ID.")
    parser.add_argument("--split", default="train", help="Dataset split.")
    parser.add_argument("--offset", type=int, default=0, help="Starting row index.")
    parser.add_argument("--limit", type=int, default=10, help="Number of images to download (5000 for full).")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "data", help="Output data directory.")
    args = parser.parse_args()

    images_dir = args.out_dir / "images"
    manifest_path = args.out_dir / "manifest.jsonl"
    fetch_via_datasets_server(
        dataset=args.dataset,
        split=args.split,
        offset=args.offset,
        limit=args.limit,
        images_dir=images_dir,
        manifest_path=manifest_path,
    )
    print(f"Prepared manifest at {manifest_path} and images in {images_dir}")


if __name__ == "__main__":
    main()
