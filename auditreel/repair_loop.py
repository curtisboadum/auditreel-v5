# @status: green — bounded QA/repair cycle (SOP Step 52, brain hard rule 18)
# @issues: none
# @todo: none
#
# SOP Step 52 describes this loop precisely — two repair passes, then stop; if the
# output hash does not materially change, raise NO_PROGRESS_DETECTED — and nothing has
# ever implemented it. A described guardrail is not a guardrail.
#
# Hard rule 18 requires the triad on any bounded automatic cycle:
#
#   iteration ceiling    MAX_REPAIR_PASSES, counted here, not remembered
#   no-progress detector render hash compared pass over pass
#   spend cap            token/attempt budget owned by the caller, checked here
#
# And the human gate: this loop may re-render as often as it is allowed to, but it can
# never mark a reel CAMPAIGN_READY. Only a person watching it with sound does that.

"""Run QA, repair, re-render — under a ceiling that actually stops."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

MAX_REPAIR_PASSES = 2


class NoProgress(Exception):
    """The repair changed nothing. Continuing would just burn passes."""


class BudgetExhausted(Exception):
    pass


@dataclass
class Pass:
    index: int
    render_hash: str
    blocking_failures: list[str]
    findings_addressed: list[str] = field(default_factory=list)


@dataclass
class LoopResult:
    passes: list[Pass] = field(default_factory=list)
    stopped_because: str = ""

    @property
    def clean(self) -> bool:
        return bool(self.passes) and not self.passes[-1].blocking_failures

    def to_dict(self) -> dict:
        return {
            "passes": [
                {
                    "index": p.index,
                    "render_hash": p.render_hash,
                    "blocking_failures": p.blocking_failures,
                    "findings_addressed": p.findings_addressed,
                }
                for p in self.passes
            ],
            "stopped_because": self.stopped_because,
            "clean": self.clean,
            # Never inferred from a clean loop. SOP's final gate is a person.
            "CAMPAIGN_READY": False,
            "STATUS": "AWAITING_HUMAN_APPROVAL" if self.clean else "BLOCKED_FOR_HUMAN_REVIEW",
        }


def run(
    *,
    render: Callable[[int], str],
    qa: Callable[[], list[str]],
    repair: Callable[[list[str]], list[str]],
    max_passes: int = MAX_REPAIR_PASSES,
    budget_remaining: Callable[[], float] | None = None,
    min_budget: float = 1.0,
) -> LoopResult:
    """Render, check, repair, repeat — bounded three separate ways.

    `render` returns the hash of what it produced. `qa` returns blocking failures.
    `repair` is given those failures and returns what it actually changed.

    The generator and the evaluator are deliberately separate callables: the thing that
    fixes the reel must not also be the thing that decides the reel is fixed.
    """
    result = LoopResult()

    for index in range(max_passes + 1):      # pass 0 is the initial render
        if budget_remaining is not None and budget_remaining() < min_budget:
            result.stopped_because = "BUDGET_EXHAUSTED"
            raise BudgetExhausted(
                f"stopped before pass {index}: remaining budget below {min_budget}"
            )

        render_hash = render(index)
        failures = qa()
        current = Pass(index=index, render_hash=render_hash, blocking_failures=failures)

        if result.passes and result.passes[-1].render_hash == render_hash and index > 0:
            result.passes.append(current)
            result.stopped_because = "NO_PROGRESS_DETECTED"
            raise NoProgress(
                f"pass {index} produced an identical render ({render_hash[:12]}). "
                "The repair did not change the output, so further passes cannot help."
            )

        result.passes.append(current)

        if not failures:
            result.stopped_because = "CLEAN"
            return result

        if index == max_passes:
            result.stopped_because = "MAX_PASSES_REACHED"
            return result

        current.findings_addressed = repair(failures)
        if not current.findings_addressed:
            result.stopped_because = "REPAIR_DECLINED"
            return result

    result.stopped_because = "MAX_PASSES_REACHED"
    return result


def write_history(result: LoopResult, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result.to_dict(), indent=2) + "\n")
    return path
