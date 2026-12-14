from contextvars import ContextVar
from dataclasses import dataclass


class RunStopped(RuntimeError):
    """A safe, terminal workflow failure."""


@dataclass
class RunBudget:
    max_steps: int
    max_tokens: int
    steps: int = 0
    tokens: int = 0

    def enter_step(self):
        if self.steps >= self.max_steps:
            raise RunStopped("This run reached its workflow step limit.")
        self.steps += 1

    def output_allowance(self, input_bound, max_output):
        available = self.max_tokens - self.tokens - input_bound
        if available <= 0:
            raise RunStopped("This run reached its model token budget.")
        return min(max_output, available)

    def record_tokens(self, total):
        self.tokens += total


active_budget: ContextVar[RunBudget | None] = ContextVar("run_budget", default=None)
