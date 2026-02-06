from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from mouthpiece_llm import extract_json_object, normalize_model_output, render_display_text, sanitize_intent
from response_engine import generate_mouthpiece


def get_coze_token() -> str:
    return str(os.environ.get("COZE_API_TOKEN", "") or "").strip()


def get_coze_bot_id() -> str:
    return str(os.environ.get("COZE_BOT_ID", "") or "").strip()


def get_coze_user_id() -> str:
    return str(os.environ.get("COZE_USER_ID", "") or "").strip() or "web-user"


def get_coze_base_url() -> str:
    return str(os.environ.get("COZE_API_BASE", "") or "").strip() or "https://api.coze.cn"


def generate_mouthpiece_via_coze(payload: Dict[str, Any], timeout_s: float = 22.0) -> Dict[str, Any]:
    token = get_coze_token()
    bot_id = get_coze_bot_id()
    if not token:
        raise RuntimeError("missing_coze_api_token")
    if not bot_id:
        raise RuntimeError("missing_coze_bot_id")

    user_id = get_coze_user_id()
    base_url = get_coze_base_url().rstrip("/")

    intent = str(payload.get("intent", "") or "")
    safe_intent, safety_flags = sanitize_intent(intent)

    generation_mode = str(payload.get("generation_mode", "direct") or "direct").strip().lower()
    draft_data = None
    if generation_mode in {"polish", "draft", "scaffold"}:
        draft = generate_mouthpiece({**payload, "intent": safe_intent})
        draft_data = draft.get("data")

    messages = build_coze_messages(payload, safe_intent=safe_intent, draft=draft_data)

    chat = coze_chat_v3(
        base_url=base_url,
        token=token,
        bot_id=bot_id,
        user_id=user_id,
        messages=messages,
        stream=False,
        auto_save_history=True,
        timeout_s=timeout_s,
    )

    answer_content = fetch_final_answer_content(
        base_url=base_url,
        token=token,
        conversation_id=str(chat["conversation_id"]),
        chat_id=str(chat["chat_id"]),
        timeout_s=timeout_s,
    )

    obj = extract_json_object(answer_content)
    data = normalize_model_output(obj, payload)
    data.setdefault("model", {})
    data["model"]["tier"] = str(payload.get("model", "") or "").strip()

    if safety_flags:
        data.setdefault("risk_flags", [])
        data["risk_flags"] = safety_flags + list(data.get("risk_flags") or [])
        data.setdefault("safety", {})
        data["safety"]["action"] = "rewrite"

    text = render_display_text(data)
    return {
        "type": "mouthpiece_reply",
        "text": text,
        "data": data,
        "meta": {
            "type": "mouthpiece",
            "provider": "coze",
            "bot_id": bot_id,
            "conversation_id": str(chat["conversation_id"]),
            "chat_id": str(chat["chat_id"]),
            "generated_at": int(time.time()),
        },
    }


def build_coze_messages(payload: Dict[str, Any], safe_intent: str, draft: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    target = str(payload.get("target", "") or "").strip() or "对方"
    relationship = str(payload.get("relationship", "") or "").strip()
    scenario = str(payload.get("scenario", "") or "").strip() or "其他"
    style = str(payload.get("style", "") or "").strip().lower()
    try:
        intensity = int(payload.get("intensity", 35) or 35)
    except Exception:
        intensity = 35

    alt1, alt2 = _strategy_variant_labels(style, scenario)

    system = "\n".join(
        [
            "你是一个中文互联网“嘴替”写作引擎，输出必须可直接复制发送。",
            "你必须遵守：不输出仇恨、违法、明确人身攻击、隐私泄露。",
            "你必须只用用户选择的风格输出：1 个最优 + 2 个同风格备选。",
            "备选不允许切换到其他风格。",
            "输出必须是严格 JSON（不要 markdown，不要解释）。",
            "JSON 字段必须包含：recommended_text, alternatives(长度2), follow_ups(数组), risk_flags(数组), context, tone, safety。",
            "风格定义：polite/straight/green_tea/freakout。",
        ]
    )

    parts = [
        "按以下信息生成嘴替回复：",
        f"对谁说：{target}",
        f"关系备注：{relationship}",
        f"场景：{scenario}",
        f"用户选择的风格（只能用这个）：{style}",
        f"怒怼值（0-100）：{max(0, min(100, int(intensity)))}",
        f"备选策略：备选1用“{alt1}”；备选2用“{alt2}”。",
        "用户原始表达：",
        safe_intent,
    ]
    if draft:
        parts += [
            "",
            "这是本地规则引擎生成的草稿（更模板，但结构完整）。请保持语义一致，改写得更像真人：",
            json.dumps(draft, ensure_ascii=False),
        ]

    user = "\n".join(parts)

    return [
        {"role": "user", "content": system + "\n\n" + user, "content_type": "text"},
    ]


def _strategy_variant_labels(style: str, scenario: str) -> Tuple[str, str]:
    if scenario in {"职场", "客服投诉"}:
        if style == "polite":
            return "给台阶但立规矩版", "带行动项与时间点版"
        if style == "straight":
            return "短句边界版", "带验收/截止时间版"
        if style == "green_tea":
            return "温柔提醒版", "礼貌但不退让版"
        if style == "freakout":
            return "不留把柄版", "更爆但不脏版"
        return "给台阶版", "立规矩版"

    if style == "polite":
        return "更温和版", "更坚定版"
    if style == "straight":
        return "更柔一点版", "更硬一点版"
    if style == "green_tea":
        return "更甜一点版", "更阴阳一点版"
    if style == "freakout":
        return "不留把柄版", "更爆一点版"
    return "更温和版", "更坚定版"


def coze_chat_v3(
    base_url: str,
    token: str,
    bot_id: str,
    user_id: str,
    messages: List[Dict[str, Any]],
    stream: bool,
    auto_save_history: bool,
    timeout_s: float,
) -> Dict[str, str]:
    url = base_url.rstrip("/") + "/v3/chat"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    body = {
        "bot_id": bot_id,
        "user_id": user_id,
        "stream": bool(stream),
        "auto_save_history": bool(auto_save_history),
        "additional_messages": messages,
    }
    raw = _http_json(url, headers=headers, body=body, method="POST", timeout_s=timeout_s)
    data = raw.get("data") or {}
    conversation_id = str(data.get("conversation_id", "") or "")
    chat_id = str(data.get("id", "") or "")
    if not conversation_id or not chat_id:
        raise RuntimeError("coze_bad_chat_response")
    return {"conversation_id": conversation_id, "chat_id": chat_id}


def fetch_final_answer_content(
    base_url: str,
    token: str,
    conversation_id: str,
    chat_id: str,
    timeout_s: float,
) -> str:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    deadline = time.time() + max(3.0, float(timeout_s))
    status = "in_progress"
    while time.time() < deadline:
        retrieve_url = base_url.rstrip("/") + "/v3/chat/retrieve"
        params = {"conversation_id": conversation_id, "chat_id": chat_id}
        raw = _http_json(retrieve_url, headers=headers, body=None, method="GET", timeout_s=min(8.0, timeout_s), params=params)
        data = raw.get("data") or {}
        status = str(data.get("status", "") or "")
        if status == "completed":
            break
        if status == "failed":
            raise RuntimeError("coze_chat_failed")
        time.sleep(0.45)

    if status != "completed":
        raise RuntimeError("coze_chat_timeout")

    list_url = base_url.rstrip("/") + "/v3/chat/message/list"
    params = {"conversation_id": conversation_id, "chat_id": chat_id}
    raw = _http_json(list_url, headers=headers, body=None, method="GET", timeout_s=min(10.0, timeout_s), params=params)
    messages = raw.get("data") or []
    content = extract_assistant_answer(messages)
    if not content:
        raise RuntimeError("coze_no_answer")
    return content


def extract_assistant_answer(messages: Any) -> str:
    if not isinstance(messages, list):
        return ""
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role", "") or "")
        msg_type = str(m.get("type", "") or "")
        content = str(m.get("content", "") or "")
        if role == "assistant" and msg_type in {"answer", "final"} and content:
            return content
    for m in messages:
        if isinstance(m, dict) and str(m.get("role", "") or "") == "assistant":
            c = str(m.get("content", "") or "")
            if c:
                return c
    return ""


def _http_json(
    url: str,
    headers: Dict[str, str],
    body: Optional[Dict[str, Any]],
    method: str,
    timeout_s: float,
    params: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    final_url = url
    if params:
        final_url = url + "?" + urllib.parse.urlencode(params)

    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(final_url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"coze_http_{e.code}") from e
    except Exception as e:
        raise RuntimeError("coze_request_failed") from e

    try:
        obj = json.loads(raw)
    except Exception as e:
        raise RuntimeError("coze_bad_json") from e

    if isinstance(obj, dict) and int(obj.get("code", 0) or 0) != 0:
        raise RuntimeError(f"coze_api_error_{obj.get('code')}")
    if not isinstance(obj, dict):
        raise RuntimeError("coze_unexpected_response")
    return obj

