"""Deterministic recovery decisions; no browser writes or network requests."""
def recovery_decision(result, current):
    status = result.get("status")
    if result.get("sent"):
        if not result.get("verified"):
            return {"mode": "reconcile", "delay": 30, "reason": "Submission uncertain; verify existing comment before any new send."}
        if not result.get("notion_logged"):
            return {"mode": "reconcile", "delay": 30, "reason": "Comment verified; synchronize its record without reposting."}
    if status == "human_action_required":
        return {"mode": "human", "delay": 60, "reason": result.get("human_action_reason", "Human action required.")}
    if status == "platform_limited":
        failures = current.get("consecutive_platform_failures", 0) + 1
        return {"mode": "diagnose" if failures >= 2 else "retry", "delay": min(120, 30 * failures),
                "reason": "Repeated interaction failure; read-only diagnosis before further writes.", "failures": failures}
    if status == "error":
        return {"mode": "reconcile", "delay": 15, "reason": "Worker failed; reconcile possible submission before retry."}
    return {"mode": "normal", "delay": 5, "reason": ""}
