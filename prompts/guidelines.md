# Annotation Guidelines: Batch API, Prompt Caching & Quality Control

## 1. Caption Policy (Does the model see the dataset caption?)

**No.** The dataset's original `caption` column is **never passed to `gpt-6.3-astra`**.

- Astra generates its own caption `p` directly from the image pixels: *"short natural caption of subjects, setting and appearance. Omit layout, depth order, IDs and coordinates."*
- **Why:** Original captions in `minit2i-sft-5k` frequently include spatial/layout phrases (*"on the left"*, *"in the foreground"*, *"behind the table"*) or synthetic generation-prompt artifacts. Feeding them to Astra would leak spatial layout into conditions **A** (`A.txt`) and **B** (`B.json`), breaking the controlled comparison against spatial conditions **C–J**.
- The original dataset caption is still preserved in `data/manifest.jsonl` for downstream reference if you ever need it.

---

## 2. Independent 1-Pass Requests

Every image is annotated in a **completely independent, stateless request**:
- **System / developer `instructions`:** exact contents of `prompts/system_prompt.md` (~955 tokens).
- **User `input`:**
  1. `input_text`: `"Image size: {W} x {H} pixels. Return compact JSON."` (~15 tokens)
  2. `input_image`: base64 data URL of the image at `detail: "high"` (~1,229 tokens for 1024×1024)
- **Total input context:** **2,199 tokens** per 1024×1024 image.

Do **not** pack multiple images into one request or reuse a multi-turn conversation across images:
- Multi-turn history grows quadratically ($O(N^2)$) and risks crossing the 272K long-context pricing cliff.
- Independent requests enable **50% Batch API discounts**, clean per-image retries, and zero cross-image contamination.

---

## 3. Using OpenAI Batch API (50% Discount)

For annotating hundreds or thousands of images (e.g., all 5,000 in `minit2i-sft-5k`), always use the **Batch API**:
- **Discount:** **50% off** both input tokens (\$4.00/1M vs \$8.00/1M) and output + reasoning tokens (\$20.00/1M vs \$40.00/1M).
- **Endpoint:** `/v1/responses` with `completion_window: "24h"`.
- **File size limit:** OpenAI enforces a **200 MB** maximum per `.jsonl` batch file (and max 50,000 requests). Because base64-encoded 1024×1024 images are ~150–300 KB each, `scripts/02_build_batch_jsonl.py` automatically shards requests into `<= 150 MB` `.jsonl` files (typically ~500–700 images per shard, ~8–10 shards for 5,000 images).
- **Custom IDs:** Each line uses `custom_id = <image_id>` so outputs map 1-to-1 back to `outputs/annotations/<image_id>.json`.

---

## 4. Prompt Caching Mechanics

OpenAI's automatic prompt caching discounts repeated prefix tokens by **95%** (\$0.40/1M vs \$8.00/1M on standard real-time calls), subject to two rules:
1. **1,024-token minimum prefix:** Automatic prompt caching only activates when the shared static prefix is **≥ 1,024 tokens**.
   - Note that `prompts/system_prompt.md` alone is ~955 tokens (just under 1,024 tokens), so single-pass calls with the bare prompt report `cached_tokens = 0`.
   - If you run **real-time** calls (`scripts/04b_run_realtime_cached.py`) and want prompt caching on the system prompt, pass `--enable-cache-prefix` (which prepends a concise, non-intrusive 80-token formatting/consistency checklist so the static prefix crosses 1,024 tokens) and a shared `prompt_cache_key`.
2. **Why Batch API still dominates:** On `gpt-6.3-astra`, **75–88% of total cost is output + reasoning tokens** (\$40/1M standard, \$20/1M Batch), while input tokens are only 12–25%. Batch API cuts the *entire* bill (including output and reasoning) in half, whereas prompt caching only discounts the ~1,024-token text prefix (~10% savings).

---

## 5. Choosing Reasoning Effort (`hybrid` vs `medium` vs `high`)

Category-weighted projections for `MohammadJafari01/minit2i-sft-5k` (5,000 images: `indoor` 1000, `people` 1000, `objects` 750, `urban` 750, `animals` 500, `vehicles` 400, `nature` 350, `graphics` 250) on `gpt-6.3-astra`:

| Mode | Mean / Image (Batch 50%) | 5,000 Images (Batch) | Notes |
|---|---:|---:|---|
| **`hybrid` (Default)** | **\$0.0493** | **~\$246** | `high` for `indoor` (1,000), `medium` for all other categories (4,000). Stays well under \$300 while boosting hardest 3D rooms. |
| `medium` | \$0.0365 | ~\$182 | Lowest cost (~ \$118 under \$300). |
| `high` | \$0.0742 | ~\$371 | Highest 1-pass 3D alignment across all categories, but exceeds \$300. |

- Default in `02_build_batch_jsonl.py` is `--reasoning hybrid --high-categories indoor`.

---

## 6. Storage & On-Demand Conditioning

- **Canonical storage:** Store only the compact JSON returned by Astra at `outputs/annotations/<image_id>.json` (~2–5 KB per image; ~15 MB for all 5,000 images).
- **Never store pre-rendered PNGs for all 5,000 images unless needed:** Conditions **A–J** (`A.txt`, `B.json`–`J.json`, `E.png`–`H.png`, `J.png`, overlays, and HTML viewers) are deterministic functions of `(answer.json, source_image)` and can be generated **on demand** in milliseconds via `src/conditioning.py` or `scripts/05_render_conditioning.py`.
- **Exit codes from `kit/preview.py --strict`:**
  - `0`: valid JSON, zero review flags
  - `1`: valid JSON, all A–J conditions generated, one or more geometric/overlap/contact review flags recorded in `checks.json` (note: flags like `G_no_visible_fill` on overlapping flat artwork are often benign)
  - `2`: invalid JSON or schema error (re-queue that `image_id`)
