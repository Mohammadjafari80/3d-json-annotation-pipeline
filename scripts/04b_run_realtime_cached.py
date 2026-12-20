"""Real-time concurrent runner with automatic prompt caching (for small pilots / testing).

Uses /v1/responses independently per image, stores outputs/annotations/<image_id>.json,
and writes exact metered costs (including cached_tokens) to outputs/realtime_cost.csv.
Pass --enable-cache-prefix so the static instructions cross OpenAI's 1,024-token caching threshold.
"""
from __future__ import annotations

import argparse
import base64
import csv
import json
import mimetypes
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
from src.pricing import compute_cost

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
    return f"data:{mime};base64,{base64.b64encode(image_path.read_bytes()).decode('ascii')}"


def clean_and_minify(raw: str) -> str:
    s = raw.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    return json.dumps(json.loads(s), ensure_ascii=False, separators=(",", ":"))


def annotate_one(
    api_key: str,
    record: dict,
    images_dir: Path,
    annotations_dir: Path,
    instructions: str,
    model: str,
    reasoning_effort: str,
    cache_key: str | None,
) -> dict:
    client = OpenAI(api_key=api_key)
    image_id = record["image_id"]
    img_path = images_dir / record["file"]
    w, h = record["width"], record["height"]

    kwargs = {
        "model": model,
        "reasoning": {"effort": reasoning_effort},
        "instructions": instructions,
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": f"Image size: {w} x {h} pixels. Return compact JSON."},
                    {"type": "input_image", "image_url": encode_data_url(img_path), "detail": "high"},
                ],
            }
        ],
    }
    if cache_key:
        kwargs["prompt_cache_key"] = cache_key

    t0 = time.perf_counter()
    resp = client.responses.create(**kwargs)
    elapsed_s = round(time.perf_counter() - t0, 2)

    minified = clean_and_minify(resp.output_text)
    (annotations_dir / f"{image_id}.json").write_text(minified, encoding="utf-8")

    usage = resp.usage
    in_tok = getattr(usage, "input_tokens", 0) or 0
    out_tok = getattr(usage, "output_tokens", 0) or 0
    cached_tok = getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", 0) or 0
    reas_tok = getattr(getattr(usage, "output_tokens_details", None), "reasoning_tokens", 0) or 0
    costs = compute_cost(in_tok, out_tok, cached_tok, is_batch=False)

    print(
        f"[{image_id}] {elapsed_s}s | in={in_tok} (cached={cached_tok}), "
        f"out={out_tok} (reas={reas_tok}) | actual=${costs['std_actual_usd']:.4f}",
        flush=True,
    )
    return {
        "image_id": image_id,
        "elapsed_s": elapsed_s,
        "input_tokens": in_tok,
        "cached_tokens": cached_tok,
        "output_tokens": out_tok,
        "reasoning_tokens": reas_tok,
        "actual_usd": costs["std_actual_usd"],
        "batch_equiv_usd": costs["batch_50pct_usd"],
    }


def main() -> None:
    load_dotenv(REPO_ROOT / ".env")
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        print(f"ERROR: OPENAI_API_KEY not set in {REPO_ROOT / '.env'}", file=sys.stderr)
        sys.exit(1)

    parser = argparse.ArgumentParser(description="Run independent real-time annotation with prompt caching.")
    parser.add_argument("--manifest", type=Path, default=REPO_ROOT / "data/manifest.jsonl")
    parser.add_argument("--images-dir", type=Path, default=REPO_ROOT / "data/images")
    parser.add_argument("--annotations-dir", type=Path, default=REPO_ROOT / "outputs/annotations")
    parser.add_argument("--prompt", type=Path, default=REPO_ROOT / "prompts/system_prompt.md")
    parser.add_argument("--model", default="gpt-6.3-astra")
    parser.add_argument(
        "--reasoning",
        default="hybrid",
        choices=["hybrid", "low", "medium", "high", "xhigh", "max"],
        help="'hybrid' uses 'high' for --high-categories (default: indoor) and 'medium' for others.",
    )
    parser.add_argument("--high-categories", nargs="+", default=["indoor"])
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--limit", type=int, default=0, help="0 = all records in manifest.")
    parser.add_argument("--enable-cache-prefix", action="store_true", help="Pad static prefix >=1024 tokens for prompt caching.")
    parser.add_argument("--cache-key", default="minit2i-astra-v1")
    args = parser.parse_args()

    args.annotations_dir.mkdir(parents=True, exist_ok=True)
    instructions = args.prompt.read_text(encoding="utf-8").strip()
    if args.enable_cache_prefix:
        instructions += CACHE_PREFIX_ADDON

    records = [
        json.loads(line)
        for line in args.manifest.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    pending = [r for r in records if not (args.annotations_dir / f"{r['image_id']}.json").exists()]
    if args.limit > 0:
        pending = pending[: args.limit]
    if not pending:
        print("All manifest records already annotated.")
        return

    high_cats = {c.lower() for c in args.high_categories}
    rows = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                annotate_one,
                api_key,
                rec,
                args.images_dir,
                args.annotations_dir,
                instructions,
                args.model,
                ("high" if (rec.get("category") or "").lower() in high_cats else "medium")
                if args.reasoning == "hybrid"
                else args.reasoning,
                args.cache_key if args.enable_cache_prefix else None,
            )
            for rec in pending
        ]
        for fut in as_completed(futs):
            rows.append(fut.result())

    csv_path = REPO_ROOT / "outputs/realtime_cost.csv"
    fieldnames = ["image_id", "elapsed_s", "input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens", "actual_usd", "batch_equiv_usd"]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    mean_usd = sum(r["actual_usd"] for r in rows) / len(rows)
    print(f"\nDone ({len(rows)} images). Mean actual=${mean_usd:.4f} | Batch-equiv=${mean_usd * 0.5:.4f} | Saved {csv_path}")


if __name__ == "__main__":
    main()
