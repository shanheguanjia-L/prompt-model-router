"""在模型錯配時提供有限資訊，所有輸入錯誤均安靜放行。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_OFF_FILE = Path.home() / ".config" / "prompt_model_router_off"
DEFAULT_STATE_DIR = Path.home() / ".cache" / "prompt-model-router"
STATUSLINE_FILE = Path.home() / ".claude" / "statusline-last.json"
MAX_PAYLOAD = 1_048_576
_SYSTEM_TAGS = ("<system-reminder>", "<task-notification>", "<system>")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()


def check_and_mark_seen(state_dir: Path, conv_id: str, prompt: str, turn_id: str = "", invocation_num: int = 0) -> bool:
    """狀態僅保存雜湊，明確的新輪次不沿用前一輪的去重結果。"""
    if not conv_id:
        return False
    try:
        state_dir = Path(state_dir)
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(state_dir, 0o700)
        seen_file = state_dir / "seen.json"
        seen = {}
        if seen_file.is_file() and not seen_file.is_symlink():
            raw = json.loads(seen_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                seen = {key: value for key, value in raw.items() if isinstance(key, str) and isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", key) and re.fullmatch(r"[0-9a-f]{64}", value)}
        key = _digest(conv_id + "\0" + turn_id)
        value = _digest(prompt)
        already_seen = seen.get(key) == value and invocation_num != 1
        seen.pop(key, None)
        seen[key] = value
        seen = dict(list(seen.items())[-100:])
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=state_dir, prefix=".seen-", delete=False) as stream:
            temporary = Path(stream.name)
            os.chmod(temporary, 0o600)
            json.dump(seen, stream, separators=(",", ":"))
        try:
            temporary.replace(seen_file)
            os.chmod(seen_file, 0o600)
        finally:
            temporary.unlink(missing_ok=True)
        return already_seen
    except Exception:
        return False


def _model_from_record(record: Any) -> str | None:
    if not isinstance(record, dict):
        return None
    model = record.get("model")
    if isinstance(model, str) and model.strip():
        return model.strip()
    if isinstance(model, dict) and isinstance(model.get("id"), str):
        return model["id"].strip() or None
    message = record.get("message")
    if isinstance(message, dict):
        return _model_from_record(message)
    return None


def detect_current_model(data: dict[str, Any]) -> str | None:
    """優先採用 payload，否則讀取尾端 assistant 記錄，廠商不設限。"""
    direct = _model_from_record(data)
    if direct:
        return direct
    path = data.get("transcript_path")
    if isinstance(path, str):
        try:
            with open(path, "rb") as stream:
                stream.seek(0, os.SEEK_END)
                stream.seek(max(0, stream.tell() - 131072))
                tail = stream.read(131072).decode("utf-8", errors="replace")
            for line in reversed(tail.splitlines()):
                try:
                    record = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(record, dict) and record.get("type", record.get("role")) == "assistant":
                    model = _model_from_record(record)
                    if model:
                        return model
        except (OSError, ValueError):
            pass
    try:
        status = json.loads(STATUSLINE_FILE.read_text(encoding="utf-8"))
        if isinstance(status, dict) and data.get("session_id") and status.get("session_id") == data["session_id"]:
            return _model_from_record(status)
    except (OSError, ValueError, RecursionError):
        pass
    value = os.environ.get("PMR_CURRENT_MODEL")
    return value.strip() if value and value.strip() else None


def _translate(lang: str, key: str, **values: Any) -> str:
    from .i18n import translate
    return translate(lang, key, **values)


def build_guidance(res: dict[str, Any], explicit_query: bool, platform: str) -> tuple[str, str]:
    """僅輸出分類與註冊表資料，不引用使用者素材。"""
    status = (res.get("model_fit") or {}).get("status", "unknown")
    if not explicit_query and status not in ("underpowered", "overkill"):
        return "", ""
    lang = res.get("output_lang", "zh-TW")
    fields = {"level": res["level"], "level_name": res["level_name"], "status": status, "thinking": res["thinking_effort"]}
    summary = _translate(lang, "hook_summary", **fields)
    message = summary + "\n" + _translate(lang, "hook_explicit" if explicit_query else "hook_" + status)
    choices = list((res.get("models") or {}).values())
    if choices:
        message += "\n" + " | ".join(str(item) for item in choices)
    return message, summary


def _has_prompt_echo(message: str, prompt: str) -> bool:
    if len(prompt) < 12:
        return False
    return any(prompt[index:index + 12] in message for index in range(len(prompt) - 11))


def is_conversational_short_reply(text: str) -> bool:
    if not text.strip() or text.lstrip().startswith(("/",) + _SYSTEM_TAGS):
        return True
    from .core import evaluate
    result = evaluate(text, lang="zh-TW").to_dict()
    return result["intent"] == "chat" and not result.get("explicit_routing", False)


def handle_payload(data: Any, state_dir: Path = DEFAULT_STATE_DIR, off_file: Path = DEFAULT_OFF_FILE, *, lang: str = "zh-TW", registry=None) -> str:
    """接受任意 JSON 值；錯誤、未知模型及無錯配時均維持平台的靜默值。"""
    is_other = isinstance(data, dict) and (data.get("hookEventName") == "PreInvocation" or "lastUserInput" in data)
    empty = "{}" if is_other else ""
    try:
        if not isinstance(data, dict) or Path(off_file).exists():
            return empty
        raw = data.get("lastUserInput") if is_other else data.get("prompt")
        if not isinstance(raw, str) or len(raw) > MAX_PAYLOAD:
            return empty
        prompt = raw.strip()
        if not prompt or prompt.startswith(("/",) + _SYSTEM_TAGS):
            return empty
        from .core import evaluate
        current = data.get("modelName") if is_other else detect_current_model(data)
        if not isinstance(current, str):
            current = None
        result = evaluate(prompt, current_model=current, lang=lang, registry=registry).to_dict()
        explicit = bool(result.get("explicit_routing", False))
        if result.get("intent") == "chat" and not explicit:
            return empty
        status = (result.get("model_fit") or {}).get("status", "unknown")
        if not explicit and status not in ("underpowered", "overkill"):
            return empty
        if is_other:
            conversation = data.get("conversationId")
            conversation = conversation if isinstance(conversation, str) else ""
            turn = next((data[key] for key in ("turnId", "turn_id", "userTurnId", "requestId") if isinstance(data.get(key), str)), "")
            invocation = data.get("invocationNum", 0)
            invocation = invocation if isinstance(invocation, int) else 0
            if check_and_mark_seen(state_dir, conversation, prompt, turn, invocation):
                return empty
        message, badge = build_guidance(result, explicit, "antigravity" if is_other else "claude")
        if not message:
            return empty
        if _has_prompt_echo(message, prompt):
            message = result["level"]
            badge = result["level"]
        if is_other:
            output = {"injectSteps": [{"systemMessage": {"systemMessage": message, "metadata": {"user_markdown": "> " + badge}}}]}
        else:
            output = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
        return json.dumps(output, ensure_ascii=False)
    except Exception:
        return empty


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test")
    parser.add_argument("--model")
    parser.add_argument("--lang", choices=("auto", "en", "zh-TW", "zh-CN", "ja"), default="zh-TW")
    parser.add_argument("--registry")
    parser.add_argument("--platform", choices=("claude", "antigravity"), default="claude")
    args = parser.parse_args(argv)
    try:
        if args.test is not None:
            data = {"hookEventName": "PreInvocation", "lastUserInput": args.test, "modelName": args.model} if args.platform == "antigravity" else {"hook_event_name": "UserPromptSubmit", "prompt": args.test, "model": args.model}
        else:
            raw = sys.stdin.buffer.read(MAX_PAYLOAD + 1) if hasattr(sys.stdin, "buffer") else sys.stdin.read(MAX_PAYLOAD + 1)
            if len(raw) > MAX_PAYLOAD:
                return 0
            data = json.loads(raw)
        output = handle_payload(data, lang=args.lang, registry=args.registry)
        if output:
            print(output)
    except Exception:
        pass
    return 0
