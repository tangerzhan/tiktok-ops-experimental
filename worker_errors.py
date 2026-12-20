"""Classify executor connection failures without confusing them with TikTok limits."""
def execution_failure(log_text, returncode, log_name):
    text=log_text.lower()
    reason=None
    if 'workspace routing discovery failed' in text:
        reason='Codex workspace routing discovery failed'
    elif ('403 forbidden' in text or 'status 403' in text) and ('chatgpt.com' in text or 'responses websocket' in text):
        reason='Codex service connection returned HTTP 403'
    return {'status':'error','platform':'tiktok','sent':False,'verified':False,'notion_logged':False,
            'failure_kind':'executor_connection' if reason else 'worker_exit',
            'summary':f'{reason or ("Codex exited with code "+str(returncode))}; see {log_name}',
            'human_action_reason':''}
