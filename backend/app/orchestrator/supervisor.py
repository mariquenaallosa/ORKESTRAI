from app.orchestrator.plan import TaskStatus


def assess(*, failed: bool, cancelled: bool) -> TaskStatus:
    """Decide the final status of a task that started running.

    Cancellation wins over both success and failure, so a run cancelled while a
    task was in flight never reports that task's late output.
    """
    if cancelled:
        return "cancelled"
    if failed:
        return "failed"
    return "completed"
