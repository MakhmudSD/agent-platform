from contextlib import contextmanager

from app.core.run_limits import RunStopped
from app.core.run_trace import trace_step


@contextmanager
def approved_mutation(action: str, run_id: str, approval: dict):
    with trace_step("human_tool", action, arguments={"run_id": run_id, "actor": approval.get("approver_name")}) as step:
        if approval.get("authorized_action") != action or approval.get("authorization_run_id") != run_id:
            raise RunStopped("This operation requires an authorized human decision.")
        yield step
