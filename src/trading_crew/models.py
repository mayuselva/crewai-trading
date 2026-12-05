"""Pydantic types: the fixed shapes of data passed between parts of the system.

Learning note: with `output_pydantic=Decision`, CrewAI shows this shape to the AI
and turns its answer into a real `Decision` object. Code then reads
`decision.action` safely instead of guessing from free text.
The `description=` texts are shown to the AI, so they work as extra instructions.
"""

from enum import StrEnum

from pydantic import BaseModel, Field

from trading_crew.safety.sanitize import clean_text, wrap_news

MAX_PROMPT_TEXT_CHARS = 300  # each AI sentence passed on to the next crew is cut to this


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

    def as_prompt_text(self) -> str:
        """Short text for the next crew's prompt (numbers from Python, news in NEWS markers)."""
        numbers = self.model_dump(include=set(PriceFacts.model_fields))
        if None in numbers.values():
            prices = f"Price data not available for {self.ticker}."
        else:
            prices = PriceFacts(**numbers).as_text(self.ticker)
        summary = clean_text(self.summary, MAX_PROMPT_TEXT_CHARS)
        return f"{prices}\n{wrap_news(self.headlines)}\nSummary: {summary}"


class Case(BaseModel):
    """The bull's or the bear's argument."""

    points: list[str] = Field(
        min_length=1, max_length=5, description="3 to 5 short points, each citing a fact"
    )
    strength: int = Field(ge=1, le=10, description="How strong the case is, 1 to 10")

    def as_prompt_text(self) -> str:
        """Short text for the next crew's prompt."""
        points = "\n".join(f"- {clean_text(p, MAX_PROMPT_TEXT_CHARS)}" for p in self.points)
        return f"Strength {self.strength} out of 10.\n{points}"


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


class RiskReview(BaseModel):
    """The risk reviewer's verdict. It can only veto: it never turns a HOLD into a trade."""

    approved: bool = Field(description="true only if the risk tool found no problems")
    issues: list[str] = Field(default_factory=list, max_length=5, description="Problems found")
    feedback_for_judge: str = Field(default="", description="One short sentence")


class Account(BaseModel):
    """The broker account numbers the risk rules need."""

    equity: float  # cash + value of all shares
    cash: float
    last_equity: float  # equity at the end of the last trading day (for today's loss)


class OrderPlan(BaseModel):
    """An order Python wants to place. Every field is set by Python, never by the AI."""

    ticker: str
    action: Action
    quantity: int = Field(ge=0)  # whole shares only; 0 means "no room to trade"
    price: float = Field(gt=0)  # latest price, used to estimate the order value
    confidence: float = Field(ge=0, le=1)  # the judge's confidence
    client_order_id: str  # TICKER-YYYYMMDD: at most one order per stock per day

    @property
    def estimated_value(self) -> float:
        """About how many dollars this order moves."""
        return self.quantity * self.price

    def as_text(self) -> str:
        """One short line, e.g. 'BUY 7 AAPL at about $270.00 (about $1,890.00)'."""
        return (
            f"{self.action.value} {self.quantity} {self.ticker} at about ${self.price:,.2f} "
            f"(about ${self.estimated_value:,.2f})"
        )


class OrderResult(BaseModel):
    """What happened at the order gate."""

    placed: bool
    reason: str
    order_id: str | None = None

    @classmethod
    def blocked(cls, reason: str) -> "OrderResult":
        """No order was placed, and why."""
        return cls(placed=False, reason=reason)
