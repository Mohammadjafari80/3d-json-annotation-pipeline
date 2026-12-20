"""Build OpenAI Batch API JSONL shards for /v1/responses.

Each line is an independent 1-pass request with:
- instructions = prompts/system_prompt.md (exact ASTRA.md; optional >=1024-token cache prefix)
- user input   = dimensions instruction + base64 high-detail image (NO dataset caption)
- custom_id    = image_id

Automatically shards output files under --max-mb (default 150 MB, safely below OpenAI's 200 MB limit)
and skips any image_id that already has an annotation in outputs/annotations/<image_id>.json.
"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

CACHE_PREFIX_ADDON = (
    "\n\nAdditional strict formatting reminders for deterministic local expansion:\n"
    "- Output must be a single valid minified JSON object with no leading/trailing prose or code fences.\n"
    "- Verify every element in `o` has positive width, depth, height, and positive-area visible box `b` within [0,1000].\n"
    "- Ensure `o` is strictly sorted by increasing visible box centre x, then centre y.\n"
    "- Keep all numerical values finite and rounded per the precision rules above.\n"
)


def encode_data_url(image_path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(image_path))
    if not mime:
        mime = "image/jpeg"
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def build_request_line(
    record: dict,
    images_dir: Path,
    instructions: str,
    model: str,
    reasoning_effort: str,
    detail: str,
    cache_key: str | None,
) -> str:
    img_path = images_dir / record["file"]
    w, h = record["width"], record["height"]
    body: dict = {
        "model": model,
        "reasoning": {"effort": reasoning_effort},
        "instructions": instructions,
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": f"Image size: {w} x {h} pixels. Return compact JSON."},
                    {"type": "input_image", "image_url": encode_data_url(img_path), "detail": detail},
                ],
            }
        ],
    }
    if cache_key:
        body["prompt_cache_key"] = cache_key

    line_obj = {
        "custom_id": record["image_id"],
        "method": "POST",
        "url": "/v1/responses",
        "body": body,
    }
    return json.dumps(line_obj, ensure_ascii=False) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Build sharded OpenAI Batch API JSONL files.")
    parser.add_argument("--manifest", type=Path, default=REPO_ROOT / "data/manifest.jsonl")
    parser.add_argument("--images-dir", type=Path, default=REPO_ROOT / "data/images")
    parser.add_argument("--annotations-dir", type=Path, default=REPO_ROOT / "outputs/annotations")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "outputs/batch_inputs")
    parser.add_argument("--prompt", type=Path, default=REPO_ROOT / "prompts/system_prompt.md")
    parser.add_argument("--model", default="gpt-6.3-astra")
    parser.add_argument(
        "--reasoning",
        default="hybrid",
        choices=["hybrid", "low", "medium", "high", "xhigh", "max"],
        help="Reasoning effort. 'hybrid' uses 'high' for --high-categories (default: indoor) and 'medium' for all others (~$246 Batch for 5k).",
    )
    parser.add_argument(
        "--high-categories",
        nargs="+",
        default=["indoor"],
        help="Categories assigned 'high' reasoning when --reasoning hybrid is used.",
    )
    parser.add_argument("--detail", default="high", choices=["low", "high", "auto"])
    parser.add_argument("--max-mb", type=float, default=150.0, help="Max MB per JSONL shard (<200MB OpenAI limit).")
    parser.add_argument("--max-lines", type=int, default=50000, help="Max lines per JSONL shard.")
    parser.add_argument("--enable-cache-prefix", action="store_true", help="Append ~80-token checklist so prefix >=1024 tokens for prompt caching.")
    parser.add_argument("--cache-key", default="minit2i-astra-v1", help="prompt_cache_key for routing cache hits.")
    parser.add_argument("--skip-existing", action="store_true", default=True)
    args = parser.parse_args()

    instructions = args.prompt.read_text(encoding="utf-8").strip()
    if args.enable_cache_prefix:
        instructions = instructions + CACHE_PREFIX_ADDON

    args.out_dir.mkdir(parents=True, exist_ok=True)
    max_bytes = int(args.max_mb * 1024 * 1024)

    records = [
        json.loads(line)
        for line in args.manifest.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    shard_idx = 0
    cur_bytes = 0
    cur_lines = 0
    cur_file = None
    total_written = 0
    skipped = 0
    shard_paths: list[Path] = []

    def open_next_shard():
        nonlocal shard_idx, cur_bytes, cur_lines, cur_file
        if cur_file is not None:
            cur_file.close()
        shard_idx += 1
        cur_bytes = 0
        cur_lines = 0
        p = args.out_dir / f"batch_shard_{shard_idx:03d}.jsonl"
        shard_paths.append(p)
        cur_file = open(p, "w", encoding="utf-8")

    high_cats = {c.lower() for c in args.high_categories}
    effort_counts: dict[str, int] = {}

    for rec in records:
        image_id = rec["image_id"]
        if args.skip_existing and (args.annotations_dir / f"{image_id}.json").exists():
            skipped += 1
            continue

        if args.reasoning == "hybrid":
            rec_cat = (rec.get("category") or "").lower()
            effort = "high" if rec_cat in high_cats else "medium"
        else:
            effort = args.reasoning
        effort_counts[effort] = effort_counts.get(effort, 0) + 1

        line = build_request_line(
            record=rec,
            images_dir=args.images_dir,
            instructions=instructions,
            model=args.model,
            reasoning_effort=effort,
            detail=args.detail,
            cache_key=args.cache_key if args.enable_cache_prefix else None,
        )
        line_bytes = len(line.encode("utf-8"))
        if cur_file is None or (cur_bytes + line_bytes > max_bytes) or (cur_lines >= args.max_lines):
            open_next_shard()

        cur_file.write(line)
        cur_bytes += line_bytes
        cur_lines += 1
        total_written += 1

    if cur_file is not None:
        cur_file.close()

    print(
        f"Wrote {total_written} requests across {len(shard_paths)} shard(s) in {args.out_dir} "
        f"(skipped {skipped} already annotated; effort breakdown: {effort_counts})."
    )
    for p in shard_paths:
        print(f"  - {p.name}: {p.stat().st_size / (1024 * 1024):.2f} MB")


if __name__ == "__main__":
    main()
