# 3D JSON Annotation Pipeline

End-to-end pipeline for annotating images from [`MohammadJafari01/minit2i-sft-5k`](https://huggingface.co/datasets/MohammadJafari01/minit2i-sft-5k) (or any custom image folder) into structured 3D scene JSONs with **GPT-6.3 Astra** using the OpenAI **Batch API** (50% discount) and **Prompt Caching**, storing each annotation as a compact JSON, and generating all **A–J matched spatial conditioning inputs** on demand.

## Repository Structure

```text
3d-json-annotation-pipeline/
├── README.md
├── .env.example
├── .gitignore
├── requirements.txt
├── prompts/
│   ├── system_prompt.md              # Standalone ASTRA.md prompt (no tool/harness text)
│   └── guidelines.md                 # Caption policy, Batch API, caching & cost guide
├── kit/                              # Self-contained conditioning-kit (compact.py, preview.py, geometry.py, viewers)
├── src/
│   ├── pricing.py                    # Token & USD cost calculator (Standard, Cached, Batch 50%)
│   └── conditioning.py               # Python API for on-demand A–J conditioning generation
└── scripts/
    ├── 01_prepare_dataset.py         # Download images + manifest.jsonl from Hugging Face
    ├── 02_build_batch_jsonl.py       # Build sharded <=150MB Batch API JSONL files (/v1/responses)
    ├── 03_submit_and_poll_batch.py   # Upload shards, submit Batch jobs, poll & download outputs
    ├── 04_parse_batch_outputs.py     # Save outputs/annotations/<image_id>.json + cost_report.csv
    ├── 04b_run_realtime_cached.py    # Real-time concurrent runner with prompt caching (for small pilots)
    └── 05_render_conditioning.py     # On-demand CLI to generate any/all A–J conditioning types
```

## Quick Start

### 1. Install & Configure API Key

```bash
pip install -r requirements.txt
cp .env.example .env
# Edit .env and set OPENAI_API_KEY=sk-...
```

### 2. Download Dataset Samples (or Full 5k)

```bash
# Pilot with 10 images:
python scripts/01_prepare_dataset.py --limit 10

# Full 5,000-image dataset:
python scripts/01_prepare_dataset.py --limit 5000
```

Images are saved under `data/images/` and metadata under `data/manifest.jsonl`.

### 3. Annotate via OpenAI Batch API (Recommended — 50% Off)

```bash
# 3a. Build <=150MB JSONL shards (default: category-hybrid — 'high' for indoor, 'medium' for all other categories)
python scripts/02_build_batch_jsonl.py --reasoning hybrid

# 3b. Upload shards, create /v1/responses Batch jobs, and poll until complete
python scripts/03_submit_and_poll_batch.py --poll

# 3c. Parse results into outputs/annotations/<image_id>.json + cost_report.csv
python scripts/04_parse_batch_outputs.py
```

*(Customize which categories get `high` reasoning with `--high-categories indoor urban`, or force a uniform level with `--reasoning medium` / `--reasoning high`. For quick small tests of 5–20 images without waiting on the 24h Batch queue, use `scripts/04b_run_realtime_cached.py --reasoning hybrid --workers 5`.)*

### 4. Generate Any Conditioning Type (A–J) On Demand

Once `outputs/annotations/<image_id>.json` is stored, you never need to call the API again. Generate any subset of conditions **A–J** on demand:

```bash
# Render all A-J conditions + overlays + HTML viewer for one image:
python scripts/05_render_conditioning.py --image-id blip3o60k__dalle3__1004 --overlay

# Render only specific conditions (e.g., A, C, F, H) with flat depth:
python scripts/05_render_conditioning.py --image-id blip3o60k__dalle3__1004 --conditions A C F H --flat-depth

# Render for all annotated images in outputs/annotations/:
python scripts/05_render_conditioning.py --all --workers 4
```

Or directly from Python (e.g., inside a training/evaluation dataloader):

```python
from pathlib import Path
from src.conditioning import generate_conditioning

result = generate_conditioning(
    annotation_path=Path("outputs/annotations/blip3o60k__dalle3__1004.json"),
    image_path=Path("data/images/blip3o60k__dalle3__1004.jpg"),
    out_dir=Path("outputs/rendered/blip3o60k__dalle3__1004"),
    conditions=["A", "C", "F", "H"],
    overlay=False,
    flat_depth=False,
)
print(result["conditions"])  # {"A": [...], "C": [...], "F": [...], "H": [...]}
```

## Matched Conditioning Types (A–J)

| ID | Files | Conditioning Representation |
|---|---|---|
| **A** | `A.txt` | Caption only (no layout or spatial cues) |
| **B** | `B.json` | Caption + object descriptions |
| **C** | `C.json` | B + normalized 2D bounding boxes |
| **D** | `D.json` | B + camera parameters + oriented 3D cuboids |
| **E** | `E.json` + `E.png` | Caption, colour bindings + 2D coloured outlines |
| **F** | `F.json` + `F.png` | Caption, colour bindings + depth-tinted 3D wireframes |
| **G** | `G.json` + `G.png` | Caption, colour bindings + solid 2D rectangles (far-to-near) |
| **H** | `H.json` + `H.png` | Caption, colour bindings + solid 3D cuboids (per-pixel ray occlusion) |
| **I** | `I.json` | C + explicit centre depth (`depth_z_m`) |
| **J** | `J.json` + `J.png` | H with depth tint disabled (isolates depth shading) |

## Cost Reference (`gpt-6.3-astra`, 1024×1024, Category-Weighted for `minit2i-sft-5k`)

Weighted by the exact `minit2i-sft-5k` category quotas (`indoor` 1000, `people` 1000, `objects` 750, `urban` 750, `animals` 500, `vehicles` 400, `nature` 350, `graphics` 250):

| Mode | Reasoning Assignment | Mean / Image (Batch 50%) | Projected 5,000 Images (Batch) |
|---|---|---:|---:|
| **Category-Hybrid (Default)** | `high` on `indoor` (1,000), `medium` on rest (4,000) | **\$0.0493** | **~\$246** |
| Uniform `medium` | `medium` on all 5,000 | \$0.0365 | ~\$182 |
| Uniform `high` | `high` on all 5,000 | \$0.0742 | ~\$371 |

> **Why Category-Hybrid?** Complex indoor rooms benefit most from `high` reasoning (+0.15 3D→2D IoU, 12 → 1 geometric errors in pilot tests), while keeping total 5,000-image Batch spend comfortably under \$300 (~\$54 safety margin).

## Sharing & Reusing Annotations

All annotations are stored as compact JSON files (~2–5 KB each, ~2–4 MB zipped for 5,000 images) under `outputs/annotations/<image_id>.json`.

**To share a completed run:**

```bash
# macOS / Linux
zip -r annotations_bundle.zip outputs/annotations outputs/cost_report.csv data/manifest.jsonl

# Windows (PowerShell)
Compress-Archive -Path outputs/annotations, outputs/cost_report.csv, data/manifest.jsonl -DestinationPath annotations_bundle.zip
```

**To use a shared bundle on another machine:**
1. Extract `annotations_bundle.zip` into the repo root (so JSONs land in `outputs/annotations/`).
2. Download the source images with `python scripts/01_prepare_dataset.py --limit 5000`.
3. Generate any conditioning types (A–J) on demand with `python scripts/05_render_conditioning.py` or `src.conditioning.generate_conditioning()`.

## Important Notes

- **Caption source:** Astra **does not** see the dataset's original caption. It writes its own layout-free caption `p` from the image so conditions A and B remain clean baselines.
- **Prompt caching:** See [prompts/guidelines.md](prompts/guidelines.md) for details on the 1,024-token caching threshold, `prompt_cache_key`, and Batch API sharding.
