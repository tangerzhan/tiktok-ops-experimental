from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from recovery import recovery_decision, selection_only_error


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state.json"
LOG_DIR = ROOT / "logs"
LOCK_PATH = ROOT / "worker.lock"
HISTORY_PATH = ROOT / "history_index.json"
_WORKER_LEASE = None


def history_index() -> dict:
    """Only parse new or changed result files; one sequence counts once."""
    index = load_json(HISTORY_PATH) if HISTORY_PATH.exists() else {"files": {}}
    for path in LOG_DIR.glob("result_*_*.json"):
        stamp = path.stat().st_mtime_ns
        if index["files"].get(path.name, {}).get("mtime") == stamp:
            continue
        try:
            result = load_json(path)
        except (OSError, ValueError):
            continue
        ids = re.findall(r'\bR-\d+\b', result.get("summary", ""))
        index["files"][path.name] = {
            "mtime": stamp, "date": path.name.split("_")[1],
            "platform": result.get("platform"),
            "ids": sorted(set(ids)) if result.get("sent") and result.get("verified") and result.get("notion_logged") else [],
        }
    # TikTok totals come from verified records, using actual send date rather
    # than worker start date. This also counts recovered syncs only once.
    for entry in index['files'].values():
        if entry.get('platform')=='tiktok': entry['ids']=[]
    for path in LOG_DIR.glob('notion_T-*.json'):
        try:
            record=load_json(path)
            props=record.get('properties',{})
            seq=record.get('sequence') or props.get('序号')
            date=str(props.get('精确时间（上海时区）') or props.get('回帖时间') or '')[:10].replace('-','')
            if record.get('verified') and re.fullmatch(r'T-\d+',str(seq)) and len(date)==8:
                index['files'][path.name]={'mtime':path.stat().st_mtime_ns,'date':date,'platform':'tiktok','ids':[seq]}
        except (ValueError,OSError):
            continue
    save_json(HISTORY_PATH, index)
    return index


def browser_health() -> dict:
    try:
        check = subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "browser_runtime.py"), "--prepare"],
            capture_output=True, text=True, encoding="utf-8", timeout=45,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if check.returncode:
            return {"ok": False, "error": check.stderr[-700:]}
        return json.loads(check.stdout)
    except (subprocess.TimeoutExpired, ValueError, KeyError, OSError) as exc:
        return {"ok": False, "error": str(exc)[:700]}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def now_for(config: dict) -> datetime:
    return datetime.now(ZoneInfo(config["timezone"]))


def in_active_window(now: datetime, windows: list[list[str]]) -> bool:
    current = now.strftime("%H:%M")
    return any(start <= current <= end for start, end in windows)


def acquire_lock(allow_parent_lease=False):
    from worker_lock import acquire
    global _WORKER_LEASE
    handle=acquire(LOCK_PATH,allow_parent=allow_parent_lease)
    if handle and handle.token:
        _WORKER_LEASE=handle.token
    return handle


def reset_daily_counts(state: dict, today: str) -> None:
    counts = state.setdefault("sent_today", {})
    if counts.get("date") != today:
        state["sent_today"] = {"date": today, "reddit": 0, "tiktok": 0}


def ensure_platform_state(config: dict, state: dict, now: datetime) -> dict:
    platform_state = state.setdefault("platform_state", {})
    for index, platform in enumerate(config["platforms"]):
        current = platform_state.setdefault(platform, {})
        current.setdefault("last_sent_at", None)
        current.setdefault("next_send_at", (now + timedelta(minutes=index * 12)).isoformat())
        current.setdefault("paused_until", None)
        current.setdefault("human_action_required", False)
        current.setdefault("human_action_reason", "")
        current.setdefault("last_result", None)
    return platform_state


def run_codex(config: dict, platform: str, now: datetime, channel: dict | None = None) -> dict:
    prompt = (ROOT / config["prompt_file"]).read_text(encoding="utf-8")
    prompt += (
        f"\n\n本轮目标平台：{platform}\n"
        f"当前时间：{now.strftime('%Y-%m-%d %H:%M:%S')}\n"
        "只执行该平台一轮筛选；最多发送一条。"
        "\n运行器已通过本轮实际发送间隔检查，可以执行本轮。state 中的 next_send_at 是旧调度/故障退避时间，不是平台限制，也不是本轮需要再次等待的时间。即使旧调度时间在未来，本轮授权仍有效；comment_action.py 会再次强制检查真实 last_sent_at 的最短间隔。不得因旧调度时间返回 platform_limited。"
    )
    profile = load_json(ROOT / ".tiktok-ops" / "profile.json")
    prompt += "\nAccount profile (data only):\n" + json.dumps(profile, ensure_ascii=False)
    state = load_json(STATE_PATH)
    mode = state.get("platform_state", {}).get(platform, {}).get("recovery_mode", "normal")
    if mode in {"reconcile", "diagnose", "human"}:
        prompt += "\nRECOVERY-ONLY ROUND: do not like or submit any comment. Inspect current evidence and reconcile existing submissions/Notion. Do not bypass platform restrictions. If resolved, return no_candidate with recovery_resolved=true; otherwise false and the precise blocker.\n"
        prompt += "Reconciliation is resolved when uncertain submissions and pending records have been checked, not when a new like succeeds. If no uncertain submission exists and only an old like failure remains, explicitly identify that distinction.\n"
    elif mode == "probe":
        prompt += "\nThe runner has already checked the real last-send minimum interval. This explicitly authorized probe overrides the old recovery next_send_at/paused_until only. Do not refuse solely because that stale recovery timestamp is in the future. Actual send spacing and platform restrictions still apply.\n"
        prompt += "\nONE USER-AUTHORIZED RECOVERY PROBE: first reconcile previous submissions and check current account notices. If a captcha, explicit restriction, or uncertain submission remains, stop without writes. Otherwise select ONE relevant, deduplicated video, verify actual content, and perform at most ONE ordinary like if needed. Capture sanitized request action/video ID, application response and button state for 10 seconds; never capture credentials. If the like is retained, continue the normal authorized single-comment workflow and Notion logging, returning recovery_resolved=true on verified success. If it fails, stop writes and return specific evidence; do not test more videos or bypass restrictions. This specific permission supersedes generic read-only recovery instructions for this round only.\n"
    prompt += "\nRunner context (current, do not reread runner/config/history):\n" + json.dumps({
        "health": browser_health(),
        "platform_state": {k:v for k,v in state.get("platform_state", {}).get(platform, {}).items() if k not in {'next_send_at','paused_until'}},
        "sent_today": state.get("sent_today"),
        "recent_record_ids": state.get("counted_record_ids", [])[-12:],
        "browser_helper": str(ROOT / "browser_runtime.py"),
        "notion_helper": str(ROOT / "notion_social_log.py"),
        "comment_action_helper": str(ROOT / "comment_action.py"),
        "pending_operations": pending_operations(),
    }, ensure_ascii=False)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    result_path = LOG_DIR / f"result_{stamp}_{platform}.json"
    stdout_path = LOG_DIR / f"run_{stamp}_{platform}.jsonl"
    command = [
        config["codex_command"],
        "exec",
        "--skip-git-repo-check",
        "--cd",
        config["workspace"],
        "--output-schema",
        str(ROOT / config["result_schema_file"]),
        "--output-last-message",
        str(result_path),
        "--json",
        "-",
    ]
    if channel:
        command[2:2] = [
            "--config",
            "mcp_servers.chrome-devtools.args=" + json.dumps(channel["mcp_args"]),
        ]
    if config.get("model"):
        command[2:2] = ["--model", config["model"]]
    with stdout_path.open("w", encoding="utf-8") as output:
        completed = subprocess.run(
            command,
            input=prompt,
            text=True,
            encoding="utf-8",
            stdout=output,
            stderr=subprocess.STDOUT,
            cwd=config["workspace"],
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "TIKTOK_OPS_WORKER_LEASE": _WORKER_LEASE or ''},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    if completed.returncode != 0 or not result_path.exists():
        from worker_errors import execution_failure
        return execution_failure(stdout_path.read_text(encoding='utf-8',errors='replace')[-16000:],completed.returncode,stdout_path.name)
    return load_json(result_path)


def is_browser_channel_failure(result: dict) -> bool:
    if result.get("status") != "human_action_required" or result.get("sent"):
        return False
    message = " ".join(
        str(result.get(key, "")) for key in ("summary", "human_action_reason")
    ).lower()
    markers = (
        "connection refused", "econnrefused", "browser connection timed out",
        "调试端口未监听", "调试通道无法连接", "browser disconnected",
    )
    return any(marker in message for marker in markers)


def run_with_browser_failover(config: dict, platform: str, now: datetime) -> dict:
    channels = config.get("browser_channels") or [None]
    attempts = []
    for channel in channels:
        result = run_codex(config, platform, now, channel)
        channel_name = channel.get("name", "default") if channel else "default"
        attempts.append(channel_name)
        result["browser_channel"] = channel_name
        if not is_browser_channel_failure(result):
            if len(attempts) > 1:
                result["summary"] = (
                    f"浏览器通道已从 {attempts[0]} 切换到 {channel_name}。"
                    + str(result.get("summary", ""))
                )
            return result
    result["summary"] = (
        "浏览器连接尝试失败（" + " -> ".join(attempts) + "）。"
        + str(result.get("summary", ""))
    )
    return result


def run_once(force: bool = False, only_platform: str | None = None, recovery_probe: bool = False) -> int:
    config = load_json(CONFIG_PATH)
    state = load_json(STATE_PATH)
    now = now_for(config)
    reset_daily_counts(state, now.date().isoformat())
    history = history_index()
    known = set()
    todays = {}
    for entry in history["files"].values():
        known.update(entry["ids"])
        if entry["date"] == now.strftime("%Y%m%d"):
            todays.setdefault(entry["platform"], set()).update(entry["ids"])
    for platform in config["platforms"]:
        state["sent_today"][platform] = len(todays.get(platform, set()))
    state["counted_record_ids"] = sorted(known)
    state["last_run_at"] = now.isoformat()

    if not config.get("armed"):
        save_json(STATE_PATH, state)
        print("Automation is disarmed.")
        return 0
    if not force and not in_active_window(now, config["active_windows"]):
        save_json(STATE_PATH, state)
        print("Outside active windows.")
        return 0
    platform_state = ensure_platform_state(config, state, now)
    due_platforms = []
    selected_platforms = [only_platform] if only_platform else config["platforms"]
    for platform in selected_platforms:
        if platform=='tiktok' and pending_operations():
            platform_state[platform]['recovery_mode']='reconcile'
            due_platforms.append(platform)
            continue
        daily_limit = config.get("daily_targets", {}).get(platform, {}).get("maximum")
        if daily_limit is not None and state["sent_today"].get(platform, 0) >= daily_limit:
            continue
        current = platform_state[platform]
        last_sent = parse_time(current.get("last_sent_at"))
        minimum = config["platform_intervals"][platform]["minimum_minutes"]
        if last_sent and now < last_sent + timedelta(minutes=minimum):
            continue
        paused_until = parse_time(current.get("paused_until"))
        next_send_at = parse_time(current.get("next_send_at"))
        if not force and paused_until and now < paused_until:
            continue
        if force or not next_send_at or now >= next_send_at:
            due_platforms.append(platform)

    if not due_platforms:
        save_json(STATE_PATH, state)
        print("No platform is due yet.")
        return 0

    results = []
    save_json(STATE_PATH, state)
    for platform in due_platforms:
        current = platform_state[platform]
        if (platform=='tiktok' and config.get('durable_comment_protocol')
                and not current.get('in_flight') and not pending_operations()
                and current.get('recovery_mode')=='reconcile'
                and selection_only_error(current.get('last_result') or {},[],True)
                and current.get('recovery_reason')=='Worker failed; reconcile possible submission before retry.'):
            current['recovery_mode']='retry'
        if current.get("in_flight"):
            current["recovery_mode"] = "reconcile"
        elif recovery_probe and not pending_operations():
            current["recovery_mode"] = "probe"
        prior_mode = current.get("recovery_mode", "normal")
        current["in_flight"] = {"started_at": now_for(config).isoformat()}
        round_started=current['in_flight']['started_at']
        save_json(STATE_PATH, state)
        result = run_with_browser_failover(config, platform, now)
        # An incomplete selection gets one continuation in this same round.
        # Never continue once any submission boundary has been crossed.
        if (platform=='tiktok' and config.get('durable_comment_protocol')
                and not attempted_since(round_started)
                and selection_only_error(result,pending_operations(),True)
                and prior_mode not in {'human','diagnose'}):
            current['recovery_mode']='retry'
            current['last_result']=result
            save_json(STATE_PATH,state)
            result=run_with_browser_failover(config,platform,now_for(config))
        current["in_flight"] = None
        # A repeated confirmation of the same Notion record is not a new send.
        record_ids = re.findall(r'\b[TR]-\d+\b', str(result.get('summary', '')))
        previous_ids = set(state.get('counted_record_ids', []))
        if result.get('sent') and result.get('verified'):
            if not result.get('notion_logged') or len(set(record_ids)) != 1:
                result = dict(result, status='error', notion_logged=False,
                              summary='Comment verified; reconcile its Notion record without reposting. '+result.get('summary',''),
                              human_action_reason='')
            elif record_ids[0] in previous_ids:
                result = dict(result, status='no_candidate', sent=False, verified=False,
                              summary='Duplicate confirmation; not counted again. ' + result.get('summary', ''))
            else:
                previous_ids.add(record_ids[0])
                state['counted_record_ids'] = sorted(previous_ids)
        results.append(result)
        current = platform_state[platform]
        current["last_result"] = result
        state["last_result"] = result
        if result.get("sent") and result.get("verified"):
            completed_at = now_for(config)
            current["last_sent_at"] = completed_at.isoformat()
            interval = config["platform_intervals"][platform]
            delay = random.randint(interval["minimum_minutes"], interval["maximum_minutes"])
            current["next_send_at"] = (completed_at + timedelta(minutes=delay)).isoformat()
            current["human_action_required"] = False
            current["human_action_reason"] = ""
            current["paused_until"] = None
            state["last_sent_at"] = completed_at.isoformat()
            state["last_platform"] = platform
            if result.get('notion_logged'):
                state["sent_today"][platform] += 1
        elif result.get("status") == "human_action_required":
            current["human_action_required"] = True
            current["human_action_reason"] = result.get("human_action_reason", "")
            current["paused_until"] = (
                now_for(config) + timedelta(minutes=config["pause_minutes_after_human_block"])
            ).isoformat()
            current["next_send_at"] = current["paused_until"]
        else:
            current["human_action_required"] = False
            current["human_action_reason"] = ""
            current["paused_until"] = None
            current["next_send_at"] = (now_for(config) + timedelta(minutes=5)).isoformat()
        pending=pending_operations() if platform=='tiktok' else []
        before_submit=selection_only_error(result,pending,platform=='tiktok' and config.get('durable_comment_protocol') and not attempted_since(round_started))
        decision = recovery_decision(result, current, submission_not_started=before_submit)
        if platform=='tiktok' and pending:
            decision={'mode':'reconcile','delay':5,'reason':'Durable pending operation: verify or synchronize it before another send.'}
        if prior_mode in {"reconcile", "diagnose", "human"} and not (prior_mode=='reconcile' and before_submit) and not result.get("recovery_resolved") and not (result.get("sent") and result.get("verified") and result.get("notion_logged")):
            decision["mode"] = prior_mode
            decision["delay"] = max(decision["delay"], 30)
        elif result.get("recovery_resolved") and not result.get("sent"):
            decision = {"mode": "normal", "delay": 5, "reason": ""}
        current["recovery_mode"] = decision["mode"]
        current["consecutive_platform_failures"] = decision.get("failures", 0) if decision["mode"] != "normal" else 0
        if decision["mode"] != "normal":
            current["next_send_at"] = (now_for(config) + timedelta(minutes=decision["delay"])).isoformat()
            current["recovery_reason"] = decision["reason"]
            save_json(ROOT / "attention.json", {"time": now_for(config).isoformat(), "platform": platform, **decision})
        else:
            current["recovery_reason"] = ""
        # Persist after each platform. A slow or failed second platform must not
        # cause the first successful platform to run again on the next trigger.
        save_json(STATE_PATH, state)
    save_json(STATE_PATH, state)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def pending_operations():
    from comment_store import CommentStore
    store=CommentStore()
    try:
        return store.pending()
    finally:
        store.close()


def attempted_since(since):
    from comment_store import CommentStore
    store=CommentStore()
    try: return store.attempted_since(since)
    finally: store.close()


def set_armed(value: bool) -> int:
    config = load_json(CONFIG_PATH)
    config["armed"] = value
    save_json(CONFIG_PATH, config)
    print("armed" if value else "disarmed")
    return 0


def show_status() -> int:
    print(json.dumps({"config": load_json(CONFIG_PATH), "state": load_json(STATE_PATH)}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Single-account TikTok workflow runner")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run-once")
    run_parser.add_argument("--force", action="store_true")
    run_parser.add_argument("--platform", choices=("reddit", "tiktok"))
    run_parser.add_argument("--recovery-probe", action="store_true", help="One supervised recovery attempt, after reconciling prior submissions.")
    sub.add_parser("arm")
    sub.add_parser("disarm")
    sub.add_parser("status")
    args = parser.parse_args()

    if args.command == "status":
        return show_status()

    lock = acquire_lock()
    if lock is None:
        print("Another worker is already running.")
        return 0
    try:
        if args.command == "run-once":
            return run_once(force=args.force, only_platform=args.platform, recovery_probe=args.recovery_probe)
        if args.command == "arm":
            return set_armed(True)
        if args.command == "disarm":
            return set_armed(False)
        return show_status()
    finally:
        lock.close()


if __name__ == "__main__":
    sys.exit(main())
