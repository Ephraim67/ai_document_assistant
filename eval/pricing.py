"""Pricing constants for cost estimation.
"""

# USD per 1,000,000 tokens.
PRICING_PER_MILLION_TOKENS = {
    "text-embedding-3-small": {"input": 0.020, "output": 0.0},
    "gpt-4o-mini": {"input": 0.150, "output": 0.600},
}

DEFAULT_UNKNOWN_MODEL_PRICE = {"input": 0.0, "output": 0.0}


def cost_usd(model: str, input_tokens: int, output_tokens: int = 0) -> float:
    prices = PRICING_PER_MILLION_TOKENS.get(model, DEFAULT_UNKNOWN_MODEL_PRICE)
    return (input_tokens * prices["input"] + output_tokens * prices["output"]) / 1_000_000