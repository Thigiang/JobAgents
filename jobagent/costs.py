"""What each Claude call costs, worked out from the token counts the API returns."""

from dataclasses import dataclass, field

# $ per million tokens: input, output, cache write (5 min), cache read.
# A model missing here (for example a fallback model that answered instead) gets cost None ("unknown").
# Haiku 5.5's rates apply to prompts of 100K tokens or fewer (ours are ~15K); longer prompts cost 5x.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}


@dataclass
class Usage:
    model: str
    tokens: dict = field(default_factory=lambda: {"in": 0, "out": 0, "cache_write": 0, "cache_read": 0})

    def add(self, u):
        """Add the `usage` object of one API response."""
        self.tokens["in"] += u.input_tokens
        self.tokens["out"] += u.output_tokens
        self.tokens["cache_write"] += u.cache_creation_input_tokens or 0
        self.tokens["cache_read"] += u.cache_read_input_tokens or 0

    def cost(self) -> float | None:
        return tokens_cost(self.model, self.tokens)


def tokens_cost(model: str, t: dict) -> float | None:
    p = PRICES.get(model)
    if not p:
        return None
    return (t["in"] * p[0] + t["out"] * p[1] + t["cache_write"] * p[2] + t["cache_read"] * p[3]) / 1e6


def fmt(cost: float | None) -> str:
    return "unknown" if cost is None else f"${cost:.3f}"
