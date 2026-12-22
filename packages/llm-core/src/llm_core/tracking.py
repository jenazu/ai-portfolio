"""Running totals of tokens and cost, with an optional budget."""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock

from .errors import LLMError
from .types import LLMResponse, Usage


class BudgetExceededError(LLMError):
    """The tracker's USD budget has been used up."""


@dataclass
class CostTracker:
    """Accumulates usage across calls. Pass one to a client to track a job or session.

    Safe to share between threads.
    """

    budget_usd: float | None = None
    calls: int = 0
    usage: Usage = field(default_factory=Usage)
    cost_usd: float = 0.0
    _lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

    def record(self, response: LLMResponse) -> None:
        with self._lock:
            self.calls += 1
            self.usage = self.usage + response.usage
            self.cost_usd += response.cost_usd

    def check_budget(self) -> None:
        """Raise before a call if the budget is already spent."""
        if self.budget_usd is not None and self.cost_usd >= self.budget_usd:
            raise BudgetExceededError(
                f"Budget of ${self.budget_usd:.4f} reached (spent ${self.cost_usd:.4f})"
            )

    @property
    def remaining_usd(self) -> float | None:
        if self.budget_usd is None:
            return None
        return max(self.budget_usd - self.cost_usd, 0.0)
