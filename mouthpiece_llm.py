from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Tuple

from response_engine import generate_mouthpiece


ZHIPU_CHAT_COMPLETIONS_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"


def get_zhipu_api_key() -> str:
    return str(os.environ.get("ZHIPU_API_KEY", "") or "").strip()


def select_zhipu_model(tier: str) -> str:
    tier = (tier or "").strip().lower()
    if tier == "strong":
        return str(os.environ.get("ZHIPU_MODEL_STRONG", "") or "").strip() or "glm-4-plus"
    if tier == "general":
        return str(os.environ.get("ZHIPU_MODEL_GENERAL", "") or "").strip() or "glm-4-plus"
    return str(os.environ.get("ZHIPU_MODEL_GENERAL", "") or "").strip() or "glm-4-plus"


def choose_tier(payload: Dict[str, Any]) -> str:
    raw = str(payload.get("model", "auto") or "auto").strip().lower()
    if raw in {"general", "strong", "cheap"}:
        return raw
    if raw in {"auto", "智能", "智能/自动", "automatic"}:
        return _choose_tier_auto(payload)
    return "general"


def _choose_tier_auto(payload: Dict[str, Any]) -> str:
    scenario = str(payload.get("scenario", "") or "").strip()
    style = str(payload.get("style", "") or "").strip().lower()
    intent = str(payload.get("intent", "") or "")
    try:
        intensity = int(payload.get("intensity", 35) or 35)
    except Exception:
        intensity = 35

    risk_scenarios = {"职场", "客服投诉"}
    if scenario in risk_scenarios:
        return "strong"
    if style in {"freakout", "green_tea"} and intensity >= 60:
        return "strong"
    if len(intent) >= 650:
        return "strong"
    return "general"


def generate_mouthpiece_via_zhipu(payload: Dict[str, Any], timeout_s: float = 18.0) -> Dict[str, Any]:
    api_key = get_zhipu_api_key()
    if not api_key:
        raise RuntimeError("missing_zhipu_api_key")

    tier = choose_tier(payload)
    model_name = select_zhipu_model(tier)

    intent = str(payload.get("intent", "") or "")
    safe_intent, safety_flags = sanitize_intent(intent)

    generation_mode = str(payload.get("generation_mode", "direct") or "direct").strip().lower()
    draft_data = None
    if generation_mode in {"polish", "draft", "scaffold"}:
        draft = generate_mouthpiece({**payload, "intent": safe_intent})
        draft_data = draft.get("data")
    prompt = build_prompt(payload, safe_intent=safe_intent, draft=draft_data)
    content = zhipu_chat_completion(
        api_key=api_key,
        model=model_name,
        messages=prompt,
        temperature=_temperature_for(tier),
        max_tokens=1400,
        timeout_s=timeout_s,
    )

    obj = extract_json_object(content)
    data = normalize_model_output(obj, payload)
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
        "meta": {"type": "mouthpiece", "provider": "zhipu", "model": model_name, "generated_at": int(time.time())},
    }


def _temperature_for(tier: str) -> float:
    t = (tier or "").strip().lower()
    if t == "cheap":
        return 0.5
    if t == "strong":
        return 0.4
    return 0.35


def sanitize_intent(intent: str) -> Tuple[str, List[str]]:
    t = intent or ""
    flags: List[str] = []

    pii = bool(re.search(r"\b1\d{10}\b", t)) or bool(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", t))
    pii = pii or bool(re.search(r"\b\d{15,18}[0-9Xx]\b", t))
    if pii:
        t = re.sub(r"\b1\d{10}\b", "【手机号已隐藏】", t)
        t = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "【邮箱已隐藏】", t)
        t = re.sub(r"\b\d{15,18}[0-9Xx]\b", "【证件号已隐藏】", t)
        flags.append("输入疑似包含隐私信息，已脱敏后再调用模型")

    abuse_words = ["傻逼", "蠢货", "废物", "去死", "脑残", "垃圾", "贱", "狗东西"]
    if any(w in t for w in abuse_words):
        replacements = {
            "傻逼": "不专业",
            "蠢货": "不靠谱",
            "废物": "不合格的表现",
            "去死": "别再这样了",
            "脑残": "不讲逻辑",
            "垃圾": "很差",
            "贱": "不体面",
            "狗东西": "这类人",
        }
        for k, v in replacements.items():
            t = t.replace(k, v)
        flags.append("输入疑似包含人身攻击/辱骂，已重写为不留把柄版本后再调用模型")

    if len(t) > 3500:
        t = t[:3500]
    return t, flags


def build_prompt(payload: Dict[str, Any], safe_intent: str, draft: Dict[str, Any] | None) -> List[Dict[str, Any]]:
    target = str(payload.get("target", "") or "").strip() or "对方"
    relationship = str(payload.get("relationship", "") or "").strip()
    scenario = str(payload.get("scenario", "") or "").strip() or "其他"
    style = str(payload.get("style", "") or "").strip().lower()
    intensity = int(payload.get("intensity", 35) or 35)

    schema = {
        "recommended_text": "string",
        "alternatives": [{"label": "string", "style": "string", "text": "string"}],
        "follow_ups": ["string"],
        "risk_flags": ["string"],
        "context": {"target": "string", "relationship": "string", "scenario": "string"},
        "tone": {"style": "string", "style_label": "string", "intensity": 0},
        "safety": {"action": "none|rewrite", "pii_detected": True, "abuse_detected": True},
    }

    system = "\n".join(
        [
            "你是一个中文互联网“嘴替”写作引擎，输出必须可直接复制发送。",
            "你必须遵守：不输出仇恨、违法、明确人身攻击、隐私泄露。",
            "用户选择了一个嘴替风格，你只能用这个风格生成：1 个最优 + 2 个同风格备选。",
            "备选不允许切换到其他风格。",
            "结构多样性约束：两条备选必须与“最优回复”和彼此在结构上完全不同，包含不同的开头句、组织方式与句式；禁止复用相同的开场短语或整段模板；同一句子中连续重复 8 字以上视为违规。",
            "风格定义：",
            "- polite（体面型）：事实清晰、留台阶、立场明确，不阴阳怪气。",
            "- straight（直球型）：直接表达立场+边界+行动项，少铺垫。",
            "- green_tea（绿茶型）：表面礼貌，实际立场很硬，让对方不好反击，但不脏。",
            "- freakout（发疯型）：情绪浓，但要“不留把柄”，不出现辱骂与违法威胁。",
            "写作策略（更像真人）：",
            "- 职场：事实→影响→诉求→下一步/时间点；必要时给对方台阶。",
            "- 家庭/朋友：感受→边界→请求→如果继续会怎样（后果不是威胁，是自我保护）。",
            "- 客服投诉：问题→证据→诉求→时限→升级路径（语气可硬，但别脏）。",
            "- 网络/社媒：先拆逻辑再下结论；不输出人身攻击；一句话结束对话。",
            "输出必须是严格 JSON（不要 markdown，不要解释）。字段必须完整，结构必须与 schema 一致。",
            f"schema: {json.dumps(schema, ensure_ascii=False)}",
        ]
    )

    alt1, alt2 = _strategy_variant_labels(style, scenario)
    def _structural_variants(st: str, sc: str) -> Tuple[str, str]:
        s = (st or "").strip().lower()
        if s == "freakout":
            return "反问驱动（短句+反问，逐条拆逻辑）", "比喻驱动（类比隐喻，情绪强化，但不脏）"
        if s == "green_tea":
            return "礼貌铺垫+要点清单", "赞美+提醒+边界声明（分段）"
        if s == "straight":
            return "两到三条短句边界", "短句+明确行动项与截止时间"
        return "编号条列（1. 2. 3.）", "段落叙述（开头-正文-收束）"
    sv1, sv2 = _structural_variants(style, scenario)
    parts = [
        "请按约束生成。",
        f"对谁说：{target}",
        f"关系备注：{relationship}",
        f"场景：{scenario}",
        f"用户选择的风格（只能用这个）：{style}",
        f"怒怼值（0-100）：{intensity}",
        f"备选版本要求：只用同一风格，但策略不同。备选1用“{alt1}”；备选2用“{alt2}”。",
        f"备选结构要求：备选1采用“{sv1}”；备选2采用“{sv2}”。不得与最优或另一备选使用相同开头/句式/段落结构。",
        "用户原始表达：",
        safe_intent,
    ]
    if draft:
        parts += [
            "",
            "这是本地规则引擎生成的草稿（更模板，但结构完整）。请你在保持语义一致的前提下改写得更像真人：",
            json.dumps(draft or {}, ensure_ascii=False),
        ]

    user = "\n".join(
        [
            *parts
        ]
    )

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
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


def zhipu_chat_completion(
    api_key: str,
    model: str,
    messages: List[Dict[str, Any]],
    temperature: float,
    max_tokens: int,
    timeout_s: float,
) -> str:
    body = {
        "model": model,
        "messages": messages,
        "temperature": float(temperature),
        "max_tokens": int(max_tokens),
    }
    req = urllib.request.Request(
        ZHIPU_CHAT_COMPLETIONS_URL,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"zhipu_http_{e.code}") from e
    except Exception as e:
        raise RuntimeError("zhipu_request_failed") from e

    try:
        obj = json.loads(raw)
        return str(obj["choices"][0]["message"]["content"])
    except Exception as e:
        raise RuntimeError("zhipu_bad_response") from e


def extract_json_object(text: str) -> Dict[str, Any]:
    s = (text or "").strip()
    if s.startswith("{"):
        return json.loads(s)

    start = s.find("{")
    end = s.rfind("}")
    if start >= 0 and end > start:
        candidate = s[start : end + 1]
        return json.loads(candidate)

    raise ValueError("no_json_object_found")


def normalize_model_output(obj: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    style = str(payload.get("style", "") or "polite")
    style_label = _style_label(style)
    intensity = int(payload.get("intensity", 35) or 35)

    recommended = str(obj.get("recommended_text", "") or "").strip()
    alternatives = obj.get("alternatives") or []
    if not isinstance(alternatives, list):
        alternatives = []

    clean_alts: List[Dict[str, Any]] = []
    for alt in alternatives:
        if not isinstance(alt, dict):
            continue
        clean_alts.append(
            {
                "label": str(alt.get("label", "") or "").strip() or "备选",
                "style": style,
                "text": str(alt.get("text", "") or "").strip(),
            }
        )
        if len(clean_alts) >= 2:
            break

    while len(clean_alts) < 2:
        clean_alts.append({"label": f"备选 {len(clean_alts)+1}", "style": style, "text": ""})

    data: Dict[str, Any] = {
        "recommended_text": recommended,
        "alternatives": clean_alts,
        "follow_ups": obj.get("follow_ups") if isinstance(obj.get("follow_ups"), list) else [],
        "risk_flags": obj.get("risk_flags") if isinstance(obj.get("risk_flags"), list) else [],
        "context": {
            "target": str(payload.get("target", "") or "").strip(),
            "relationship": str(payload.get("relationship", "") or "").strip(),
            "scenario": str(payload.get("scenario", "") or "").strip(),
        },
        "tone": {"style": style, "style_label": style_label, "intensity": intensity},
        "model": {"tier": str(payload.get("model", "") or "").strip()},
        "safety": obj.get("safety") if isinstance(obj.get("safety"), dict) else {"action": "none", "pii_detected": False, "abuse_detected": False},
    }
    return data


def render_display_text(data: Dict[str, Any]) -> str:
    style_label = data.get("tone", {}).get("style_label", "")
    head = "【可复制回复（最优）】" if not style_label else f"【可复制回复（最优·{style_label}）】"
    lines = [head, str(data.get("recommended_text", "") or "").strip()]
    if data.get("risk_flags"):
        lines.append("")
        lines.append("【风险提示】")
        for x in list(data.get("risk_flags") or [])[:5]:
            lines.append(f"- {x}")
    if data.get("alternatives"):
        lines.append("")
        lines.append("【备选（同风格）】")
        for alt in list(data.get("alternatives") or [])[:2]:
            label = str(alt.get("label", "") or "").strip() or "备选"
            text = str(alt.get("text", "") or "").strip()
            lines.append(f"{label}：\n{text}".rstrip())
            lines.append("")
        if lines[-1] == "":
            lines.pop()
    if data.get("follow_ups"):
        lines.append("")
        lines.append("【对方反驳时的二次回复】")
        for x in list(data.get("follow_ups") or [])[:3]:
            lines.append(f"- {x}")
    return "\n".join(lines).strip()


def _style_label(style: str) -> str:
    s = (style or "").strip().lower()
    return {
        "green_tea": "绿茶型",
        "straight": "直球型",
        "polite": "体面型",
        "freakout": "发疯型",
    }.get(s, "体面型")
