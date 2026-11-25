"""Pydantic types: the fixed shapes of data passed between parts of the system.

Learning note: with `output_pydantic=Decision`, CrewAI shows this shape to the AI
and turns its answer into a real `Decision` object. Code then reads
`decision.action` safely instead of guessing from free text.
The `description=` texts are shown to the AI, so they work as extra instructions.
"""

from enum import StrEnum

from pydantic import BaseModel, Field


class Action(StrEnum):
    """The only three things the committee may suggest."""

    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class PriceFacts(BaseModel):
    """Exact price numbers computed by Python (never by the AI)."""

    price: float
    change_1d_pct: float
    change_20d_pct: float
    sma50: float
    rsi14: float
    volume_ratio: float

    def as_text(self, ticker: str) -> str:
        """One short line for prompts and tools."""
        return (
            f"{ticker} price {self.price:.2f} | 1d {self.change_1d_pct:+.1f}% | "
            f"20d {self.change_20d_pct:+.1f}% | SMA50 {self.sma50:.2f} | "
            f"RSI14 {self.rsi14:.0f} | volume {self.volume_ratio:.1f}x normal"
        )


class FactSheet(BaseModel):
    """The analyst's fact sheet. The AI writes `summary`; Python fills the numbers."""

    ticker: str = ""
    price: float | None = None
    change_1d_pct: float | None = None
    change_20d_pct: float | None = None
    sma50: float | None = None
    rsi14: float | None = None
    volume_ratio: float | None = None
    headlines: list[str] = Field(default_factory=list, max_length=5)
    summary: str = Field(
        min_length=1,
        description="2-3 neutral sentences. Use only numbers from your tools. No advice.",
    )


class Case(BaseModel):
    """The bull's or the bear's argument."""

    points: list[str] = Field(
        min_length=1, max_length=5, description="3 to 5 short points, each citing a fact"
    )
    strength: int = Field(ge=1, le=10, description="How strong the case is, 1 to 10")


class Decision(BaseModel):
    """The judge's decision. Only a suggestion: Python decides if anything happens."""

    action: Action
    confidence: float = Field(ge=0, le=1, description="0 to 1. Below 0.6 when unsure")
    reasons: list[str] = Field(
        min_length=1, max_length=4, description="2 to 4 short reasons citing facts"
    )
    main_risk: str = Field(min_length=1, description="The biggest risk of this decision")

    @classmethod
    def hold(cls, reason: str) -> "Decision":
        """The safe default when anything goes wrong."""
        return cls(
            action=Action.HOLD,
            confidence=0.0,
            reasons=[reason],
            main_risk="No safe decision could be made, so we do nothing.",
        )
