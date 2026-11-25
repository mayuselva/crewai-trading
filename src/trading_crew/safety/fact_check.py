"""Safety Layer 3: catch invented numbers and banned content in AI text.

The AI may only use numbers that exist in the facts. It may never choose a share
quantity, a price to trade at, or a different stock. These checks are plain Python,
so no prompt can talk its way around them.
"""

import re
from collections.abc import Iterable

from trading_crew.safety.limits import ALLOWED_SYMBOLS

# Numbers that are always fine: the 0-10 rating scale and the indicator names
# (1-day, RSI 14, 20-day, 50-day, RSI scale 100).
ALWAYS_ALLOWED: tuple[float, ...] = (*range(0, 11), 14, 20, 50, 100)
RELATIVE_TOLERANCE = 0.01  # 1%: allows rounding like 349.08 -> 349.1
ABSOLUTE_TOLERANCE = 0.5  # allows rounding small numbers like 1.9% -> 2%

# Stocks the AI must not bring into a decision about another stock:
# the official whitelist plus a few other well-known symbols.
KNOWN_SYMBOLS = ALLOWED_SYMBOLS | {"GOOG", "TSLA", "META"}

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_WORD = re.compile(r"\b[A-Z]{1,5}\b")
_BANNED = (
    (re.compile(r"\d[\d,]*\s*shares?\b", re.IGNORECASE), "a share quantity"),
    (re.compile(r"\b(?:buy|sell)\w*\s+at\s+\$?\d", re.IGNORECASE), "a price to trade at"),
    (re.compile(r"\b(?:price target|target price|stop[- ]loss)\b", re.IGNORECASE), "a trade price"),
)


def numbers_in(text: str) -> list[float]:
    """Every number written in the text, as positive floats ("1,250.5%" -> 1250.5)."""
    return [float(match.replace(",", "")) for match in _NUMBER.findall(text)]


def is_known(number: float, allowed: Iterable[float]) -> bool:
    """True if the number matches an allowed number, allowing for rounding."""
    return any(
        abs(number - abs(a)) <= max(RELATIVE_TOLERANCE * abs(a), ABSOLUTE_TOLERANCE)
        for a in allowed
    )


def unknown_numbers(text: str, facts: Iterable[float]) -> list[float]:
    """Numbers in the text that are not in the facts (likely invented)."""
    allowed = [*facts, *ALWAYS_ALLOWED]
    return [n for n in numbers_in(text) if not is_known(n, allowed)]


def banned_content(text: str, ticker: str) -> str | None:
    """Describe the first banned thing in the text, or None if it is clean."""
    for pattern, what in _BANNED:
        if pattern.search(text):
            return what
    other = sorted(set(_WORD.findall(text)) & (KNOWN_SYMBOLS - {ticker}))
    if other:
        return f"another stock ({other[0]})"
    return None
