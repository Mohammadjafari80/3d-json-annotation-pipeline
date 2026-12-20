"""Parse downloaded Batch API output JSONL files into per-image compact JSONs + cost report.

Writes:
- outputs/annotations/<image_id>.json  (one minified compact JSON per image)
- outputs/cost_report.csv              (exact metered tokens and Batch 50% USD cost)
- outputs/failed_ids.txt               (any failed/invalid custom_ids for easy re-queueing)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
from src.pricing import compute_cost


def extract_output_text(body: dict) -> str:
    """Extract assistant text from a /v1/responses batch response body."""
    if "output_text" in body and body["output_text"]:
        return body["output_text"]
    parts = []
    for item in body.get("output", []):
        if item.get("type") == "message":
            for c in item.get("content", []):
                if c.get("type") in ("output_text", "text") and c.get("text"):
                    parts.append(c["text"])
    return "\n".join(parts)


def clean_and_minify(raw: str) -> str:
    s = raw.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    obj = json.loads(s)
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse OpenAI Batch outputs into per-image JSON files.")
    parser.add_argument("--batch-out-dir", type=Path, default=REPO_ROOT / "outputs/batch_outputs")
    parser.add_argument("--annotations-dir", type=Path, default=REPO_ROOT / "outputs/annotations")
    parser.add_argument("--cost-csv", type=Path, default=REPO_ROOT / "outputs/cost_report.csv")
    parser.add_argument("--failed-txt", type=Path, default=REPO_ROOT / "outputs/failed_ids.txt")
    args = parser.parse_args()

    args.annotations_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(args.batch_out_dir.glob("*_output.jsonl"))
    if not files:
        print(f"No *_output.jsonl files found in {args.batch_out_dir}", file=sys.stderr)
        sys.exit(1)

    rows = []
    failed = []
    for fpath in files:
        for line in fpath.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            image_id = item["custom_id"]
            resp = item.get("response") or {}
            status = resp.get("status_code")
            body = resp.get("body") or {}

            if status != 200 or item.get("error"):
                failed.append((image_id, f"status={status} error={item.get('error')}"))
                continue

            usage = body.get("usage") or {}
            in_tok = usage.get("input_tokens", 0) or 0
            out_tok = usage.get("output_tokens", 0) or 0
            cached_tok = (usage.get("input_tokens_details") or {}).get("cached_tokens", 0) or 0
            reas_tok = (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0) or 0
            costs = compute_cost(in_tok, out_tok, cached_tok, is_batch=True)

            try:
                raw_text = extract_output_text(body)
                minified = clean_and_minify(raw_text)
                (args.annotations_dir / f"{image_id}.json").write_text(minified, encoding="utf-8")
            except Exception as e:
                failed.append((image_id, f"json_error={e}"))
                continue

            rows.append(
                {
                    "image_id": image_id,
                    "input_tokens": in_tok,
                    "cached_tokens": cached_tok,
                    "output_tokens": out_tok,
                    "reasoning_tokens": reas_tok,
                    "batch_usd": costs["batch_50pct_usd"],
                    "std_usd": costs["std_uncached_usd"],
                }
            )

    fieldnames = ["image_id", "input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens", "batch_usd", "std_usd"]
    with open(args.cost_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
        if rows:
            n = len(rows)
            totals = {"image_id": "total"}
            means = {"image_id": "mean"}
            for c in fieldnames[1:]:
                s = sum(r[c] for r in rows)
                totals[c] = round(s, 6)
                means[c] = round(s / n, 6)
            writer.writerow(totals)
            writer.writerow(means)

    if failed:
        args.failed_txt.write_text("\n".join(f"{iid}\t{reason}" for iid, reason in failed) + "\n", encoding="utf-8")

    total_batch = sum(r["batch_usd"] for r in rows)
    mean_batch = total_batch / len(rows) if rows else 0.0
    print(f"Saved {len(rows)} annotations to {args.annotations_dir} ({len(failed)} failed).")
    print(f"Total Batch cost: ${total_batch:.4f} | Mean per image: ${mean_batch:.4f}")
    print(f"Cost report written to {args.cost_csv}")


if __name__ == "__main__":
    main()
