"""Token pricing helpers for GPT-6.3 Astra (Standard, Cached, and Batch 50%)."""
from __future__ import annotations

# Standard context (<= 272K input tokens), USD per 1M tokens
PRICE_INPUT_PER_M = 8.00
PRICE_CACHED_INPUT_PER_M = 0.40
PRICE_OUTPUT_PER_M = 40.00  # includes reasoning tokens

# Batch API (50% discount on standard rates)
BATCH_DISCOUNT = 0.50


def compute_cost(
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    is_batch: bool = False,
) -> dict[str, float]:
    """Return USD cost breakdown for one Responses API call."""
    uncached_input = max(0, input_tokens - cached_tokens)
    std_actual = (
        uncached_input * PRICE_INPUT_PER_M
        + cached_tokens * PRICE_CACHED_INPUT_PER_M
        + output_tokens * PRICE_OUTPUT_PER_M
    ) / 1_000_000.0
    std_uncached = (
        input_tokens * PRICE_INPUT_PER_M + output_tokens * PRICE_OUTPUT_PER_M
    ) / 1_000_000.0
    batch_usd = std_uncached * BATCH_DISCOUNT
    billed = batch_usd if is_batch else std_actual
    return {
        "billed_usd": round(billed, 6),
        "std_actual_usd": round(std_actual, 6),
        "std_uncached_usd": round(std_uncached, 6),
        "batch_50pct_usd": round(batch_usd, 6),
    }
