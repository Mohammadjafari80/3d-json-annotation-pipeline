"""Upload Batch JSONL shards, create OpenAI /v1/responses Batch jobs, poll, and download outputs."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

REPO_ROOT = Path(__file__).resolve().parent.parent
TERMINAL_STATUSES = {"completed", "failed", "expired", "cancelled"}


def submit_shards(client: OpenAI, shards_dir: Path, state_path: Path) -> dict:
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"batches": {}}
    shards = sorted(shards_dir.glob("batch_shard_*.jsonl"))
    if not shards:
        print(f"No batch_shard_*.jsonl files found in {shards_dir}", file=sys.stderr)
        sys.exit(1)

    for shard in shards:
        if shard.name in state["batches"]:
            print(f"[skip] Already submitted {shard.name} -> {state['batches'][shard.name]['batch_id']}")
            continue
        print(f"[upload] Uploading {shard.name} ({shard.stat().st_size / (1024 * 1024):.2f} MB)...")
        with open(shard, "rb") as fh:
            up = client.files.create(file=fh, purpose="batch")
        batch = client.batches.create(
            input_file_id=up.id,
            endpoint="/v1/responses",
            completion_window="24h",
            metadata={"shard": shard.name, "pipeline": "3d-json-annotation-pipeline"},
        )
        state["batches"][shard.name] = {
            "input_file_id": up.id,
            "batch_id": batch.id,
            "status": batch.status,
            "output_file_id": batch.output_file_id,
            "error_file_id": batch.error_file_id,
        }
        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        print(f"[submitted] {shard.name} -> batch_id={batch.id} (status={batch.status})")
    return state


def poll_and_download(client: OpenAI, state_path: Path, out_dir: Path, interval_s: int, wait: bool) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    state = json.loads(state_path.read_text(encoding="utf-8"))

    while True:
        all_done = True
        for shard_name, info in state["batches"].items():
            b = client.batches.retrieve(info["batch_id"])
            info["status"] = b.status
            info["output_file_id"] = b.output_file_id
            info["error_file_id"] = b.error_file_id
            counts = b.request_counts
            print(
                f"[{shard_name}] {b.id} | status={b.status} | "
                f"completed={counts.completed}/{counts.total}, failed={counts.failed}"
            )
            if b.status not in TERMINAL_STATUSES:
                all_done = False

            if b.status == "completed" and b.output_file_id:
                out_file = out_dir / f"{Path(shard_name).stem}_output.jsonl"
                if not out_file.exists():
                    content = client.files.content(b.output_file_id).read()
                    out_file.write_bytes(content)
                    print(f"  -> Downloaded {out_file}")
            if b.error_file_id:
                err_file = out_dir / f"{Path(shard_name).stem}_errors.jsonl"
                if not err_file.exists():
                    content = client.files.content(b.error_file_id).read()
                    err_file.write_bytes(content)
                    print(f"  -> Downloaded errors to {err_file}")

        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        if all_done or not wait:
            break
        print(f"Waiting {interval_s}s before next status check...")
        time.sleep(interval_s)


def main() -> None:
    load_dotenv(REPO_ROOT / ".env")
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        print(f"ERROR: OPENAI_API_KEY not set in {REPO_ROOT / '.env'}", file=sys.stderr)
        sys.exit(1)

    parser = argparse.ArgumentParser(description="Submit and poll OpenAI Batch API jobs.")
    parser.add_argument("--shards-dir", type=Path, default=REPO_ROOT / "outputs/batch_inputs")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "outputs/batch_outputs")
    parser.add_argument("--state", type=Path, default=REPO_ROOT / "outputs/batch_state.json")
    parser.add_argument("--submit-only", action="store_true", help="Only upload and create batches.")
    parser.add_argument("--status-only", action="store_true", help="Only check status and download completed files.")
    parser.add_argument("--poll", action="store_true", help="Keep polling until all batches reach terminal state.")
    parser.add_argument("--interval", type=int, default=60, help="Polling interval in seconds.")
    args = parser.parse_args()

    client = OpenAI(api_key=api_key)
    if not args.status_only:
        submit_shards(client, args.shards_dir, args.state)
    if not args.submit_only:
        poll_and_download(client, args.state, args.out_dir, args.interval, wait=args.poll)


if __name__ == "__main__":
    main()
