"""Runs one AgentTask under its contract: deadline, retry ceiling, cost and action budgets, cancellation.

Outcome statuses: succeeded, failed (with error_code), timeout, budget_exhausted, cancelled, skipped.
Only transient errors are retried, and never past the task's retry_budget or deadline.
Every outcome is recorded as a task_result event, so the trace shows why a task stopped.
"""

from __future__ import annotations

from collections.abc import Callable

from app.models import AgentResult, AgentTask, TaskStatus
from app.orchestration.context import (
    AgentOutput,
    BudgetExceeded,
    DeadlineExceeded,
    RunCancelled,
    RunContext,
    ToolGateway,
    TransientToolError,
)
from app.security.permissions import PermissionViolation

Executor = Callable[[AgentTask, ToolGateway], AgentOutput]


def run_task(task: AgentTask, run: RunContext, executor: Executor) -> AgentResult:
    agent_id = f"agent:{task.agent_type}"
    started = run.clock()
    attempts = 0
    gateway = ToolGateway(run, task, agent_id)

    def finish(status: TaskStatus, error_code: str | None = None, output: AgentOutput | None = None) -> AgentResult:
        output = output or AgentOutput()
        result = AgentResult(
            task_id=task.task_id, run_id=run.run_id, agent_id=agent_id, agent_type=task.agent_type,
            status=status, evidence_ids=output.evidence_ids, findings=output.findings,
            limitations=output.limitations, error_code=error_code,
            duration_ms=int((run.clock() - started) * 1000), cost=round(gateway.task_cost, 6),
            actions=gateway.actions, attempts=attempts,
        )
        run.state.record_system("task_result", result.model_dump(mode="json"))
        return result

    if run.is_cancelled():
        return finish(TaskStatus.cancelled, "cancelled_before_start")
    if run.clock() >= min(task.deadline, run.run_deadline):
        return finish(TaskStatus.timeout, "deadline_before_start")

    while True:
        attempts += 1
        try:
            output = executor(task, gateway)
            return finish(TaskStatus.succeeded, None, output)
        except TransientToolError:
            run.retries += 1
            can_retry = attempts <= task.retry_budget and run.clock() < min(task.deadline, run.run_deadline)
            if can_retry and not run.is_cancelled():
                continue
            return finish(TaskStatus.failed, "transient_exhausted")
        except RunCancelled:
            return finish(TaskStatus.cancelled, "cancelled")
        except DeadlineExceeded:
            return finish(TaskStatus.timeout, "deadline_exceeded")
        except BudgetExceeded as exc:
            return finish(TaskStatus.budget_exhausted, f"budget_{exc.kind}")
        except PermissionViolation:
            return finish(TaskStatus.failed, "permission_denied")
        except Exception as exc:  # noqa: BLE001 - the error class is recorded, the message is not (may echo data)
            return finish(TaskStatus.failed, f"internal_{type(exc).__name__}")
