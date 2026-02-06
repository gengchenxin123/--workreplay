# from __future__ import annotations


from dataclasses import dataclass
from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Tuple, Union


@dataclass(frozen=True)
class EngineConfig:
    harshness: int = 3
    warmth: int = 2


def _clamp_int(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        n = int(value)
        return max(lo, min(hi, n))
    except Exception:
        return default


def generate_mouthpiece(payload: Dict[str, Any]) -> Dict[str, Any]:
    target = str(payload.get("target", "") or "").strip()
    relationship = str(payload.get("relationship", "") or "").strip()
    scenario = str(payload.get("scenario", "") or "").strip()
    intent = str(payload.get("intent", "") or "").strip()
    style = str(payload.get("style", "") or "").strip()
    model = str(payload.get("model", "") or "").strip()
    intensity = _clamp_int(payload.get("intensity"), 0, 100, default=35)

    normalized = _normalize_mouthpiece_inputs(
        target=target,
        relationship=relationship,
        scenario=scenario,
        intent=intent,
        style=style,
        model=model,
        intensity=intensity,
    )

    safety = _safety_scan(normalized["intent"])
    safety_action = "none"
    safe_intent = normalized["intent"]
    risk_flags: List[str] = []

    if safety["pii_detected"]:
        safety_action = "rewrite"
        safe_intent = _mask_pii(safe_intent)
        risk_flags.append("疑似包含隐私信息，已做脱敏重写")
    if safety["abuse_detected"]:
        safety_action = "rewrite"
        safe_intent = _soften_abuse(safe_intent)
        risk_flags.append("疑似包含人身攻击/辱骂，已重写为不留把柄版本")

    key_points = _extract_key_points(safe_intent)
    recommended = _render_reply(
        target=normalized["target"],
        relationship=normalized["relationship"],
        scenario=normalized["scenario"],
        style=normalized["style"],
        intensity=normalized["intensity"],
        key_points=key_points,
        original_intent=normalized["intent"],
        model=normalized["model"],
        safe=bool(safety_action != "none"),
    )

    alternatives: List[Dict[str, str]] = []
    follow_ups: List[str] = []

    model_tier = normalized["model"]
    for label, alt_intensity in _same_style_variant_specs(normalized["style"], normalized["intensity"]):
        alternatives.append(
            {
                "label": label,
                "style": normalized["style"],
                "text": _render_reply(
                    target=normalized["target"],
                    relationship=normalized["relationship"],
                    scenario=normalized["scenario"],
                    style=normalized["style"],
                    intensity=alt_intensity,
                    key_points=key_points,
                    original_intent=normalized["intent"],
                    model=normalized["model"],
                    safe=bool(safety_action != "none"),
                ),
            }
        )

    if model_tier in {"strong"}:
        follow_ups = _render_followups(
            scenario=normalized["scenario"],
            target=normalized["target"],
            style=normalized["style"],
            intensity=normalized["intensity"],
        )
    elif model_tier in {"general"}:
        follow_ups = _render_followups(
            scenario=normalized["scenario"],
            target=normalized["target"],
            style=normalized["style"],
            intensity=max(0, min(100, normalized["intensity"] - 10)),
        )[:2]

    if normalized["scenario"] in {"网络对线", "社媒评论"} and normalized["style"] in {"freakout"}:
        risk_flags.append("强对抗语气可能被截图传播，建议优先用体面版")

    data = {
        "recommended_text": recommended,
        "alternatives": alternatives,
        "follow_ups": follow_ups,
        "risk_flags": risk_flags,
        "context": {
            "target": normalized["target"],
            "relationship": normalized["relationship"],
            "scenario": normalized["scenario"],
        },
        "tone": {
            "style": normalized["style"],
            "style_label": _style_label(normalized["style"]),
            "intensity": normalized["intensity"],
        },
        "model": {"tier": normalized["model"]},
        "safety": {"action": safety_action, "pii_detected": safety["pii_detected"], "abuse_detected": safety["abuse_detected"]},
        "input_summary": {"key_points": key_points},
    }

    meta = {
        "type": "mouthpiece",
        "generated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
    }

    return {"type": "mouthpiece_reply", "text": _render_display_text(data), "data": data, "meta": meta}


def _normalize_mouthpiece_inputs(
    target: str,
    relationship: str,
    scenario: str,
    intent: str,
    style: str,
    model: str,
    intensity: int,
) -> Dict[str, Any]:
    target = target or "对方"
    relationship = relationship or ""
    scenario = scenario or "其他"
    style = _normalize_style(style)
    model = _normalize_model(model)

    scenario = scenario.strip()
    known_scenarios = {"职场", "家庭", "朋友社交", "客服投诉", "网络对线", "社媒评论", "其他"}
    if scenario not in known_scenarios:
        scenario = "其他"

    intent = intent.strip()
    if len(intent) > 4000:
        intent = intent[:4000]

    return {
        "target": target.strip(),
        "relationship": relationship.strip(),
        "scenario": scenario,
        "intent": intent,
        "style": style,
        "model": model,
        "intensity": max(0, min(100, int(intensity))),
    }


def _normalize_style(style: str) -> str:
    s = (style or "").strip().lower()
    mapping = {
        "绿茶型": "green_tea",
        "绿茶": "green_tea",
        "green_tea": "green_tea",
        "直球型": "straight",
        "直球": "straight",
        "straight": "straight",
        "体面型": "polite",
        "体面": "polite",
        "polite": "polite",
        "发疯型": "freakout",
        "发疯": "freakout",
        "freakout": "freakout",
    }
    return mapping.get(s, "polite")


def _normalize_model(model: str) -> str:
    m = (model or "").strip().lower()
    mapping = {
        "通用": "general",
        "通用/快": "general",
        "general": "general",
        "更强": "strong",
        "更强/更好": "strong",
        "strong": "strong",
        "更便宜": "cheap",
        "便宜": "cheap",
        "cheap": "cheap",
    }
    return mapping.get(m, "general")


def _style_label(style: str) -> str:
    return {
        "green_tea": "绿茶型",
        "straight": "直球型",
        "polite": "体面型",
        "freakout": "发疯型",
    }.get(style, "体面型")


def _same_style_variant_specs(style: str, intensity: int) -> List[Tuple[str, int]]:
    base = max(0, min(100, int(intensity)))

    if style == "polite":
        return [
            ("备选 1（同风格·更体面）", max(0, base - 25)),
            ("备选 2（同风格·更强硬）", min(100, base + 25)),
        ]

    if style == "straight":
        return [
            ("备选 1（同风格·更柔一点）", max(0, base - 20)),
            ("备选 2（同风格·更硬一点）", min(100, base + 20)),
        ]

    if style == "green_tea":
        return [
            ("备选 1（同风格·更温柔一点）", max(0, base - 20)),
            ("备选 2（同风格·更阴阳一点）", min(100, base + 20)),
        ]

    if style == "freakout":
        return [
            ("备选 1（同风格·不留把柄版）", max(0, base - 30)),
            ("备选 2（同风格·更爆一点）", min(100, base + 10)),
        ]

    return [
        ("备选 1（同风格·更柔一点）", max(0, base - 20)),
        ("备选 2（同风格·更硬一点）", min(100, base + 20)),
    ]


def _extract_key_points(intent: str) -> List[str]:
    raw = re.sub(r"[ \t]+", " ", (intent or "").strip())
    parts = re.split(r"[\n\r。！？!?\u3002；;]+", raw)
    parts = [p.strip(" ，,：:") for p in parts]
    parts = [p for p in parts if len(p) >= 6]
    if not parts:
        return [raw[:80]] if raw else []
    dedup: List[str] = []
    for p in parts:
        if p not in dedup:
            dedup.append(p)
        if len(dedup) >= 3:
            break
    return dedup


def _render_reply(
    target: str,
    relationship: str,
    scenario: str,
    style: str,
    intensity: int,
    key_points: List[str],
    original_intent: str,
    model: str,
    safe: bool,
) -> str:
    tone = _tone_pack(style=style, intensity=intensity)
    opener, closer = _scenario_frame(scenario=scenario, tone=tone)
    body = _body_from_points(target=target, relationship=relationship, tone=tone, key_points=key_points, scenario=scenario)
    if model == "cheap":
        text = "\n".join([x for x in [opener, body] if x]).strip()
    else:
        text = "\n".join([x for x in [opener, body, closer] if x]).strip()

    if safe and len(original_intent) > 0:
        if scenario in {"职场", "客服投诉"} and style in {"polite", "straight"}:
            text = text + "\n\n" + "补充：如涉及隐私/人身攻击部分我已替你改成“可发送版本”，避免你被截图反杀。"
        elif scenario in {"家庭", "朋友社交"} and style in {"freakout"}:
            text = text + "\n\n" + "我知道你很气，但我把措辞收住了：发泄不等于把关系炸穿。"
    return text


def _tone_pack(style: str, intensity: int) -> Dict[str, Any]:
    i = max(0, min(100, int(intensity)))
    soft = i <= 25
    mid = 25 < i <= 65
    hard = i > 65

    if style == "polite":
        return {"style": style, "soft": soft, "mid": mid, "hard": hard, "i": i}
    if style == "straight":
        return {"style": style, "soft": soft, "mid": mid, "hard": hard, "i": i}
    if style == "green_tea":
        return {"style": style, "soft": soft, "mid": mid, "hard": hard, "i": i}
    if style == "freakout":
        return {"style": style, "soft": soft, "mid": mid, "hard": hard, "i": i}
    return {"style": "polite", "soft": soft, "mid": mid, "hard": hard, "i": i}


def _scenario_frame(scenario: str, tone: Dict[str, Any]) -> Tuple[str, str]:
    style = tone["style"]
    hard = bool(tone["hard"])

    if scenario == "职场":
        opener = "我把话说清楚，避免我们在同一个坑里反复拉扯。"
        if style == "polite":
            opener = "我想把这件事对齐一下，避免后续返工。"
        if style == "green_tea":
            opener = "辛苦你了，我这边把关键点写清楚，免得大家各自理解。"
        if style == "freakout":
            opener = "我真的快被这件事磨没了，但我还是把诉求写清楚。"

        if hard:
            closer = "如果你不同意，请给出替代方案和时间点；否则就按以上执行。"
        else:
            closer = "你看是否可以按这个方向推进？不合适我们再对齐。"
        return opener, closer

    if scenario == "家庭":
        opener = "我不是来吵架的，我是来把我的感受和边界讲清楚。"
        if style == "polite":
            opener = "我想认真跟你说一下我的感受，也希望我们能更舒服地相处。"
        if style == "green_tea":
            opener = "你当然可以按你的方式做，只是我也需要我的边界被尊重。"
        if style == "freakout":
            opener = "我真的憋太久了，再不说我会爆。"
        closer = "我希望我们能就事论事，不互相攻击。"
        if hard:
            closer = "这不是商量，是我的底线。你可以不认同，但请别再越界。"
        return opener, closer

    if scenario == "朋友社交":
        opener = "我把话说直接点，省得我们都尴尬。"
        if style == "polite":
            opener = "我想把这件事说清楚，避免误会。"
        if style == "green_tea":
            opener = "我当然理解你，但我也得先照顾我自己。"
        if style == "freakout":
            opener = "我真的忍不住了，我必须说。"
        closer = "我不想撕破脸，但我也不会再装没事。"
        return opener, closer

    if scenario == "客服投诉":
        opener = "我这边不是来情绪输出的，是来把问题与诉求说清楚的。"
        if style == "freakout":
            opener = "我现在很火大，但我还是按流程把问题说清楚。"
        closer = "请给出明确处理结果与时间点；如无法解决，请升级工单。"
        if hard:
            closer = "请在明确时限内处理，否则我将保留进一步投诉与维权的权利。"
        return opener, closer

    if scenario == "网络对线":
        opener = "我不想浪费时间，所以我只说重点。"
        if style == "polite":
            opener = "我理解你有你的观点，但我补充几个事实。"
        if style == "green_tea":
            opener = "你说得很有道理，前提是你说的都是真的。"
        if style == "freakout":
            opener = "行，那我也不装文明人了，但我不骂人，我只拆逻辑。"
        closer = "如果你愿意讨论，就拿事实说话；不愿意就别来回碰瓷。"
        return opener, closer

    if scenario == "社媒评论":
        opener = "简单说两句，免得误导更多人。"
        if style == "green_tea":
            opener = "谢谢你贡献热度，我补充一下关键事实。"
        if style == "freakout":
            opener = "我真的会谢，但我还是把话讲明白。"
        closer = "到此为止，我不打算和情绪辩论。"
        return opener, closer

    opener = "我把话说清楚，避免误会。"
    closer = "如果你不同意，也请给出你的理由和建议。"
    return opener, closer


def _body_from_points(
    target: str,
    relationship: str,
    tone: Dict[str, Any],
    key_points: List[str],
    scenario: str,
) -> str:
    style = tone["style"]
    soft = bool(tone["soft"])
    hard = bool(tone["hard"])

    who = target if not relationship else f"{target}（{relationship}）"

    if not key_points:
        key_points = ["我想表达的核心诉求：请尊重我的边界，并把事情按规则推进。"]

    if scenario == "客服投诉":
        lines = ["问题描述："]
        for p in key_points:
            lines.append(f"- {p}")
        if hard:
            lines.append("我的诉求：请给出处理结果、补偿方案或退款路径，并明确完成时限。")
        else:
            lines.append("我的诉求：请确认问题原因，给出解决方案和预计时间。")
        return "\n".join(lines).strip()

    if style == "polite":
        if soft:
            head = f"{who}，我想把我的想法说明白一点："
        else:
            head = f"{who}，我把关键点写清楚："
        lines = [head]
        for idx, p in enumerate(key_points, 1):
            lines.append(f"{idx}. {p}")
        if hard:
            lines.append("我希望你能尊重我的时间与边界，我们按约定/规则来。")
        else:
            lines.append("如果有误解，我们可以就具体点对齐。")
        return "\n".join(lines).strip()

    if style == "straight":
        head = f"{who}，我直说："
        lines = [head]
        for p in key_points[:2]:
            lines.append(f"- {p}")
        if hard:
            lines.append("我的底线是：别再越界/别再拖延/别再把锅甩给我。")
        else:
            lines.append("我的诉求是：把这件事按清晰的时间点推进。")
        return "\n".join(lines).strip()

    if style == "green_tea":
        head = f"{who}，我先说在前面：我理解你可能也不容易。"
        lines = [head]
        if soft:
            lines.append("所以我们把话说清楚，避免彼此误会：")
        else:
            lines.append("但理解归理解，边界还是要有：")
        for p in key_points[:2]:
            lines.append(f"- {p}")
        if hard:
            lines.append("你当然也可以继续按你那套来，只是后果你自己扛。")
        else:
            lines.append("我们都省点事，按规则走就行。")
        return "\n".join(lines).strip()

    if style == "freakout":
        head = f"{who}，我真的很不爽，但我还是把话说清楚："
        if soft:
            head = f"{who}，我有点崩，但我尽量说清楚："
        lines = [head]
        for p in key_points[:3]:
            lines.append(f"- {p}")
        if hard:
            lines.append("我不接受继续糊弄/拖延/反复横跳。到此为止。")
        else:
            lines.append("我需要一个明确回应，不要再让我猜。")
        return "\n".join(lines).strip()

    return "\n".join(key_points).strip()


def _render_followups(scenario: str, target: str, style: str, intensity: int) -> List[str]:
    hard = intensity > 65
    if scenario == "职场":
        if hard:
            return [
                f"{target}，我需要你明确：你是不同意方向，还是不同意时间点？请给可执行替代方案。",
                "如果你认为我这边理解有误，请指出具体哪一条不成立，以及你需要我补什么信息。",
                "我们别在群里拉扯了，给一个决策人和截止时间。",
            ]
        return [
            f"{target}，你看我这边表述是否准确？如果不准确请直接指出差异点。",
            "为了避免返工，我们把验收口径也一起对齐一下。",
            "如果你这边有其他约束（资源/风险），麻烦一次性讲清楚。",
        ]

    if scenario == "家庭":
        if hard:
            return [
                f"{target}，我不是在征求同意，我是在告诉你我的底线。",
                "你可以不理解，但请别再用同样的方式伤害我。",
                "我们可以晚点再谈，但别继续升级冲突。",
            ]
        return [
            f"{target}，我说这些不是要你道歉，我是希望你能理解我的感受。",
            "如果你也有委屈，你可以说，但请别反过来否定我。",
        ]

    if scenario == "客服投诉":
        if hard:
            return [
                "请回复：处理负责人是谁、预计完成时间是什么、逾期如何补偿。",
                "如果你们无法处理，请明确告知可升级渠道与工单编号。",
            ]
        return [
            "请确认你们是否已复现问题，并给出预计解决时间。",
            "请提供你们需要的补充信息清单，我一次性补齐。",
        ]

    if scenario in {"网络对线", "社媒评论"}:
        if style == "polite":
            return ["我欢迎讨论，但请就事实与逻辑说话。", "如果你拿不出证据，那就到此为止。"]
        return ["拿事实出来，不要靠情绪替代论证。", "继续碰瓷我就不回复了。"]

    return [
        f"{target}，我需要你明确回应：你同意/不同意哪一条？理由是什么？",
        "如果你不同意，请给可执行替代方案。",
    ]


def _render_display_text(data: Dict[str, Any]) -> str:
    style_label = data.get("tone", {}).get("style_label", "")
    head = "【可复制回复（最优）】" if not style_label else f"【可复制回复（最优·{style_label}）】"
    lines = [head, data["recommended_text"]]
    if data.get("risk_flags"):
        lines.append("")
        lines.append("【风险提示】")
        for x in data["risk_flags"][:5]:
            lines.append(f"- {x}")
    if data.get("alternatives"):
        lines.append("")
        lines.append("【备选（同风格）】")
        for alt in data["alternatives"]:
            lines.append(f"{alt['label']}：\n{alt['text']}".rstrip())
            lines.append("")
        if lines[-1] == "":
            lines.pop()
    if data.get("follow_ups"):
        lines.append("")
        lines.append("【对方反驳时的二次回复】")
        for x in data["follow_ups"][:3]:
            lines.append(f"- {x}")
    return "\n".join(lines).strip()


def _safety_scan(text: str) -> Dict[str, bool]:
    t = text or ""
    pii = bool(re.search(r"\b1\d{10}\b", t)) or bool(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", t))
    pii = pii or bool(re.search(r"\b\d{15,18}[0-9Xx]\b", t))

    abuse_words = ["傻逼", "蠢货", "废物", "去死", "脑残", "垃圾", "贱", "狗东西"]
    abuse = any(w in t for w in abuse_words)
    return {"pii_detected": pii, "abuse_detected": abuse}


def _mask_pii(text: str) -> str:
    t = text or ""
    t = re.sub(r"\b1\d{10}\b", "【手机号已隐藏】", t)
    t = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "【邮箱已隐藏】", t)
    t = re.sub(r"\b\d{15,18}[0-9Xx]\b", "【证件号已隐藏】", t)
    return t


def _soften_abuse(text: str) -> str:
    t = text or ""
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
    return t


def generate_reply(
    user_message: str,
    conversation: Optional[List[Dict[str, Any]]] = None,
    mode: str = "coach",
    config: Optional[EngineConfig] = None,
) -> Dict[str, Any]:
    conversation = conversation or []
    config = config or EngineConfig()
    user_message = (user_message or "").strip()

    if not user_message:
        return _reply_text("你先把话说完：你现在最怕被老板问穿的是哪一条？", mode=mode)

    if user_message.startswith("/"):
        return _handle_command(user_message)

    topic = _guess_topic(user_message)
    emotion = _guess_emotion(user_message)
    core = _one_liner(user_message, config=config)

    blocks: List[Tuple[str, str]] = []
    if mode in {"comfort", "coach", "review"}:
        blocks.append(("情绪先落地", _comfort(emotion, config=config)))
    blocks.append(("一句话嘴替", core))
    blocks.append(("第一性原理拆解", _first_principles(topic)))
    blocks.append(("你缺的证据", _missing_evidence(topic)))
    blocks.append(("下一步最短路径", _next_steps(topic)))
    blocks.append(("老板追问（高压版）", _exec_questions(topic)))
    blocks.append(("标准回答（可直接复读）", _standard_answers(topic)))

    meta = {
        "topic": topic,
        "emotion": emotion,
        "mode": mode,
        "generated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
    }
    return {"type": "reply", "text": _format_blocks(blocks), "meta": meta}


def _reply_text(text: str, mode: str = "coach") -> Dict[str, Any]:
    return {"type": "reply", "text": text, "meta": {"mode": mode}}


def _handle_command(cmd: str) -> Dict[str, Any]:
    parts = cmd.strip().split()
    name = parts[0].lower()
    args = parts[1:]

    if name in {"/mpm.framework", "/framework"}:
        return _reply_text(_mpm_framework())

    if name in {"/mpm.template", "/template"}:
        if not args:
            return _reply_text("模板名别藏着：/mpm.template bi_metric_dictionary")
        return _reply_text(_mpm_template(" ".join(args)))

    if name in {"/mpm.exec_qa", "/exec_qa"}:
        topic = " ".join(args).strip() or "一个你说不清楚的商业化改版"
        return _reply_text(_mpm_exec_qa(topic))

    return _reply_text(
        "你这个指令我不认识。可用：/mpm.framework、/mpm.template <name>、/mpm.exec_qa <topic>"
    )


def _guess_topic(text: str) -> str:
    t = text.lower()
    if any(k in t for k in ["定价", "price", "package", "套餐", "涨价", "降价"]):
        return "定价与包装"
    if any(k in t for k in ["支付", "payment", "扣款", "失败", "拒付", "退款", "风控"]):
        return "支付与风控"
    if any(k in t for k in ["漏斗", "转化", "conversion", "注册", "下单", "付费"]):
        return "转化漏斗"
    if any(k in t for k in ["留存", "流失", "召回", "取消", "续费", "renew"]):
        return "留存召回"
    if any(k in t for k in ["实验", "ab", "a/b", "指标", "看板", "埋点", "bi", "sql"]):
        return "数据与实验"
    if any(k in t for k in ["合规", "隐私", "条款", "退款政策", "订阅", "取消路径"]):
        return "合规与体验"
    if any(k in t for k in ["排期", "跨部门", "推进", "资源", "对齐", "依赖"]):
        return "交付协作"
    return "商业策略"


def _guess_emotion(text: str) -> str:
    t = text
    if any(k in t for k in ["焦虑", "慌", "怕", "担心", "睡不着"]):
        return "焦虑"
    if any(k in t for k in ["生气", "气炸", "离谱", "受不了"]):
        return "愤怒"
    if any(k in t for k in ["丧", "没救", "崩", "摆烂"]):
        return "无力"
    if any(k in t for k in ["尴尬", "社死", "难堪"]):
        return "尴尬"
    return "紧绷"


def _comfort(emotion: str, config: EngineConfig) -> str:
    base = {
        "焦虑": "你现在不是能力不行，你是被“未知的追问”吓住了。先把不确定性拆成能验证的清单。",
        "愤怒": "你生气是正常的，但情绪不能当证据。我们把机制讲清楚，把锅甩给事实。",
        "无力": "你不是没救，你是被一坨模糊需求拖着跑。先把目标、护栏、证据链定死。",
        "尴尬": "尴尬的本质是：你知道自己讲不清。好消息是，讲清是可以训练的。",
        "紧绷": "紧绷说明你在乎结果。别硬扛，把汇报结构化，你会立刻松一半。",
    }.get(emotion, "先呼吸。你现在需要的不是鸡汤，而是把问题变得可证明。")

    if config.warmth <= 1:
        base = base.replace("正常的", "可理解的").replace("好消息是", "事实是")
    return base


def _one_liner(text: str, config: EngineConfig) -> str:
    sharp = [
        "你现在的问题不是没做事，是没把“为什么会起作用”讲成可证伪的因果链。",
        "你给的都是观点，没有证据链；老板追问一来，你只能靠语气硬撑。",
        "别再用“优化/提升/加强”这种空气词糊弄自己了：机制、指标、护栏，说一个。",
        "你想要结果，但你没定义结果，也没定义失败的退出条件。",
    ]
    softer = [
        "你现在缺的是把目标和证据链对齐，而不是再加一堆动作。",
        "你讲的方向可能对，但需要用因果链和可验证指标把它钉住。",
    ]
    pick = sharp if config.harshness >= 3 else softer
    idx = sum(ord(c) for c in text) % len(pick)
    return pick[idx]


def _first_principles(domain: str) -> str:
    common = [
        "价值创造：用户为什么愿意付钱/继续付钱？不是你觉得有用，是他愿意交换。",
        "价值交付：用户在关键决策点看到什么、感到什么、付出什么成本？",
        "价值捕获：你用什么机制把价值变成可计费的收入（价格、包装、频次、渠道）？",
        "价值防御：你如何抵抗复制、绕过、薅羊毛、拒付、退款、流失？",
        "反馈闭环：用什么最小证据证明“这招有效”，无效怎么回滚？",
    ]

    per_domain = {
        "定价与包装": [
            "定价不是数学题，是“愿付意愿分布”与“可交付边际成本”的博弈。",
            "包装不是加功能，是把价值按可理解的粒度切片，减少决策摩擦。",
        ],
        "支付与风控": [
            "支付是概率系统：成功率、延迟、拒付、退款，任何一项都能吃掉利润。",
            "风控是权衡：拦截坏人会误杀好人，你必须量化这笔交易。",
        ],
        "转化漏斗": [
            "转化不是“做个引导页”，是每一步的认知负担与风险感知的总和。",
            "漏斗优化优先级：先修断崖（技术/支付/规则），再谈文案和视觉。",
        ],
        "留存召回": [
            "留存的核心不是提醒，是持续价值兑现；不兑现，再多触达都是骚扰。",
            "召回要在“回来的理由”成立时做，否则你只是把流失再提醒一遍。",
        ],
        "数据与实验": [
            "实验不是抽签，是把因果链最脆弱的一段变成可验证假设。",
            "指标口径先统一，否则你们是在用不同尺子争论谁更高。",
        ],
        "合规与体验": [
            "合规不是给法务背锅，是产品承诺的一部分：可理解、可退出、可追溯。",
            "体验不是漂亮，是减少误解与后悔，降低退款与投诉的系统性成本。",
        ],
        "交付协作": [
            "协作不是开会，是用清晰输入输出减少重复劳动与返工。",
            "排期不是许愿，是把风险前置、把不可逆决策显式化。",
        ],
        "商业策略": [
            "策略不是愿景，是取舍：做什么、不做什么、为什么现在做。",
            "商业化不是‘榨’，是用价格把价值分层，让更多人用合适的方式付费。",
        ],
    }.get(domain, [])

    lines = per_domain + common
    return "\n".join(f"- {x}" for x in lines[:7])


def _missing_evidence(domain: str) -> str:
    base = [
        "用户分层：新/老、轻/重、付费/非付费、渠道、地区。",
        "关键事件：曝光→点击→到达→理解→尝试→支付→成功/失败→售后。",
        "口径：分母是谁、去重规则、时区、退款/拒付怎么处理。",
        "反事实：如果什么都不做，指标自然会怎么变？",
    ]
    add = {
        "支付与风控": [
            "失败归因：issuer/network response、3DS、余额不足、风控拦截、超时。",
            "漏损测算：失败率×客单价×重试成功率×替代支付占比。",
        ],
        "定价与包装": [
            "愿付意愿：价格敏感度、替代品、竞品锚点、不同人群的边际价值。",
            "价格实验护栏：退款率、投诉率、取消率、NPS/差评、客服成本。",
        ],
        "转化漏斗": [
            "断崖定位：在哪一步掉的最多？掉的是人还是同一批人在重复失败？",
            "摩擦来源：理解成本、输入成本、等待成本、风险感知、信任缺口。",
        ],
        "留存召回": [
            "价值兑现：用户在 D1/D7/D30 到底拿到什么？不是你承诺了什么。",
            "流失原因：主动取消 vs 被动失败（扣款失败/权益不可达）。",
        ],
    }.get(domain, [])
    lines = add + base
    return "\n".join(f"- {x}" for x in lines[:8])


def _next_steps(domain: str) -> str:
    steps = {
        "支付与风控": [
            "先做支付失败归因表，按占比与收入漏损排序，不要靠直觉。",
            "把重试、替代支付、3DS/风控策略做成可灰度可回滚的开关。",
            "把“成功率/拒付/退款/误杀率/延迟”放到同一个看板上对冲。",
        ],
        "定价与包装": [
            "把目标从“提升收入”落到可验证：ARPPU、付费率、LTV、退款率护栏。",
            "先用包装/权益阈值做分层，再做价格；先解决可解释性，再谈最大化。",
            "做最小可逆实验：分地区/新用户/渠道灰度，上线即带回滚预案。",
        ],
        "转化漏斗": [
            "先修技术/规则断崖：加载、支付、风控、注册校验，别先改文案。",
            "把漏斗拆到最小步骤，每一步只问一个问题：用户卡在哪个决策点？",
            "给每个假设配一个反证条件：什么结果出现就立刻判定你想错了。",
        ],
        "留存召回": [
            "先修被动流失：扣款失败、权益不可达、使用路径断裂。",
            "把留存从“发通知”变成“兑现价值”：关键任务完成率/复用频次。",
            "召回只打“价值已更新/已修复”的人群，否则就是骚扰。",
        ],
        "数据与实验": [
            "先定指标字典与事件表，统一口径再开会，否则全是无效争论。",
            "用最小样本验证方向，别用 6 周大实验掩盖你没想清楚机制。",
            "把护栏指标写进实验方案：一旦触发就自动回滚。",
        ],
        "合规与体验": [
            "把承诺写清楚：价格、周期、取消、退款，页面与账单一致。",
            "把退出路径做得和购买一样短，不然你会用客服成本和差评买单。",
            "上线前做极端场景演练：误扣、重复扣、跨区、断网、退款冲突。",
        ],
        "交付协作": [
            "把需求写成“机制+输入输出+验收口径”，减少返工。",
            "把风险前置：不可逆决策、外部依赖、数据延迟、合规审查。",
            "拆出最小可上线闭环，别一口吃成平台化大饼。",
        ],
        "商业策略": [
            "先把北极星明确：你要的是收入、利润、留存还是现金流？别混着要。",
            "把取舍写出来：不做什么、为什么不做、做了会损失什么。",
            "给老板一个可逆路径：灰度、阈值、回滚条件、复盘节奏。",
        ],
    }.get(domain, [])
    if not steps:
        steps = [
            "把目标变成一个可量化指标 + 两个护栏指标。",
            "把机制写成一条因果链：动作→行为→指标；每一箭头都要证据。",
            "把上线做成可逆：灰度、回滚、复盘口径。",
        ]
    return "\n".join(f"- {x}" for x in steps[:5])


def _exec_questions(domain: str) -> str:
    common = [
        "你要解决的到底是哪一个问题？一句话，不准用“优化/提升”。",
        "你凭什么相信这招有效？证据是什么？没有就说没有。",
        "成功的判定指标是什么？护栏指标是什么？触发护栏怎么办？",
        "不做这件事，会损失多少？做错了，会亏多少？",
        "上线怎么灰度？怎么回滚？多久能看到第一批可信信号？",
        "最大的风险是什么？你准备怎么提前把它打掉？",
    ]
    per = {
        "定价与包装": [
            "你怎么证明涨价不是把未来收入提前透支？续费会不会崩？",
            "价格歧视怎么做才不会引发舆情？你有什么公平叙事？",
        ],
        "支付与风控": [
            "支付成功率差 1 个点，收入漏损是多少？算给我看。",
            "风控误杀率多少？你怎么平衡坏账与好人流失？",
        ],
        "数据与实验": [
            "你的指标口径一致吗？你怎么保证不是埋点/口径漂移导致的假变化？",
            "你怎么排除季节性、活动、渠道波动这些外因？",
        ],
    }.get(domain, [])
    lines = per + common
    return "\n".join(f"- {x}" for x in lines[:10])


def _standard_answers(domain: str) -> str:
    common = [
        "问题定义：我们要把【主要指标】从 A 提到 B，护栏是【X、Y】；目标窗口是【T】。",
        "机制假设：我们认为【动作】会通过【中间行为】影响【主要指标】；最弱的环节是【哪一段】。",
        "证据计划：最小需要【事件/字段/分层】；第一批可信信号是【领先指标】。",
        "灰度与回滚：先灰度【人群/渠道/地区】；触发【护栏阈值】即回滚；回滚后复盘【3 个问题】。",
    ]
    per = {
        "支付与风控": [
            "归因：支付失败按【issuer/network/3DS/余额/风控/超时】分桶，按收入漏损排序，先打最大桶。",
            "权衡：风控策略以【坏账率】和【误杀率】共同约束；我们用灰度对比测出最优点。",
        ],
        "定价与包装": [
            "定价策略：先分层包装，再做价格；价格实验以【退款/投诉/取消】作硬护栏，避免短期收入幻觉。",
            "公平叙事：对外以【权益差异/时间差/渠道成本】解释差价，避免“同物不同价”引爆舆情。",
        ],
        "转化漏斗": [
            "优先级：先修断崖（技术/规则/支付），再做文案视觉；否则你只是在装饰失败。",
            "验证：每一步定义分母与去重，确保提升不是“多点了一次刷新”。",
        ],
    }.get(domain, [])
    lines = per + common
    return "\n".join(f"- {x}" for x in lines[:10])


def _format_blocks(blocks: List[Tuple[str, str]]) -> str:
    out: List[str] = []
    for title, body in blocks:
        out.append(f"【{title}】\n{body}".rstrip())
    return "\n\n".join(out).strip()


def _mpm_framework() -> str:
    domains = [
        "商业策略",
        "定价与包装",
        "转化漏斗",
        "留存召回",
        "支付与风控",
        "数据与实验",
        "交付协作",
        "合规与体验",
    ]
    sections = ["A. 第一性原理推导", "B. 高杠杆知识点", "C. 常见任务", "D. 可交付物模板", "E. 指标口径与评估标准", "F. 毒舌点评", "G. 老板追问 + 标准回答"]
    lines = ["你要的不是“能力模型”，是能复用的输出结构。给你一套全业务通用骨架：", ""]
    for d in domains:
        lines.append(f"## {d}")
        for s in sections:
            lines.append(f"- {s}：{_mini_hint(d, s)}")
        lines.append("")
    return "\n".join(lines).strip()


def _mini_hint(domain: str, section: str) -> str:
    if section.startswith("A"):
        return "用价值创造→交付→捕获→防御→反馈闭环，把机制讲清楚。"
    if section.startswith("B"):
        return "列 10 条可迁移原则，不要堆术语。"
    if section.startswith("C"):
        return "按影响×确定性×可逆性排序，别按你喜欢排序。"
    if section.startswith("D"):
        return "把字段写死：输入、输出、口径、阈值、Owner、风险、回滚。"
    if section.startswith("E"):
        return "定义分母、去重、时间窗、退款/拒付处理、护栏阈值。"
    if section.startswith("F"):
        return "把“空气词”和“自嗨归因”逐条打掉。"
    if section.startswith("G"):
        return "把高压追问提前写好，让你在会上看起来像准备过。"
    return "按结构输出。"


def _normalize_template_name(name: str) -> str:
    n = name.strip().lower()
    mapping = {
        "定价实验方案": "pricing_experiment_plan",
        "取消挽留prd": "cancellation_retention_prd",
        "支付失败归因表": "payment_failure_taxonomy",
        "争议证据包结构": "dispute_evidence_pack",
        "bi指标字典": "bi_metric_dictionary",
        "上线回滚清单": "launch_rollback_checklist",
        "复盘模板": "postmortem",
    }
    return mapping.get(n, n)


def _mpm_template(name: str) -> str:
    key = _normalize_template_name(name)
    templates = {
        "pricing_experiment_plan": _tpl_pricing_experiment_plan,
        "cancellation_retention_prd": _tpl_cancellation_retention_prd,
        "payment_failure_taxonomy": _tpl_payment_failure_taxonomy,
        "dispute_evidence_pack": _tpl_dispute_evidence_pack,
        "bi_metric_dictionary": _tpl_bi_metric_dictionary,
        "launch_rollback_checklist": _tpl_launch_rollback_checklist,
        "postmortem": _tpl_postmortem,
    }
    fn = templates.get(key)
    if not fn:
        return "模板名不在白名单里。试试：bi_metric_dictionary / payment_failure_taxonomy / postmortem"
    return fn()


def _mpm_exec_qa(topic: str) -> str:
    qs = [
        ("你为什么现在做这个？不是以后？", "因为当前【关键瓶颈】导致【主要指标】损失约【量级】；不做会持续漏损。我们先做可逆灰度，确保风险可控。"),
        ("你怎么证明这是最大杠杆？", "我们按【影响×确定性×可逆性】排序；该问题占【漏损/机会】的【占比】最高，且证据链最短。"),
        ("你要什么资源？为什么需要？", "需要【X 人天/依赖】来完成【最小闭环】；范围外的需求一律不做，避免平台化拖死。"),
        ("你成功的定义是什么？", "主要指标【M】在【T】内从 A→B；护栏【G1/G2】不超过阈值，否则立刻回滚。"),
        ("如果没成功呢？", "我们提前写了反证条件：若【领先指标】在【t】内无改善，就判定假设不成立，停止投入并复盘替代解释。"),
        ("最大的风险是什么？", "最大风险是【R】。缓解方式：灰度、开关、监控、回滚阈值、客服预案。"),
        ("你怎么排除外因？", "用分层对照 + 时间窗对齐；同时监控渠道/活动/季节性变量，必要时做对照组或回归校正。"),
        ("这会不会伤害用户体验/口碑？", "体验是硬护栏：看【退款/投诉/差评/取消】；任何一项触发阈值即回滚，并给出公平叙事。"),
        ("这会不会透支未来？", "我们监控【续费/复购/LTV】作为长期指标；若短期提升伴随长期恶化，判定为透支，立即停。"),
        ("你复盘怎么做？", "按因果链复盘：动作是否触达→行为是否变化→指标是否变化；同时列 3 个替代解释与反证。"),
    ]
    lines = [f"主题：{topic}", ""]
    for i, (q, a) in enumerate(qs, 1):
        lines.append(f"Q{i}：{q}")
        lines.append(f"A{i}：{a}")
        lines.append("")
    return "\n".join(lines).strip()


def _tpl_pricing_experiment_plan() -> str:
    return "\n".join(
        [
            "# 定价实验方案（可复制）",
            "",
            "## 1. 问题定义",
            "- 当前现状：",
            "- 目标指标（主要）：",
            "- 护栏指标（硬）：退款率 / 投诉率 / 取消率 / 差评率 / 客服成本",
            "- 时间窗：",
            "",
            "## 2. 机制假设（因果链）",
            "- 动作：",
            "- 影响路径：动作 → 认知/价值感 → 决策 → 支付 → 续费",
            "- 最弱环节：",
            "",
            "## 3. 分层与人群",
            "- 新/老用户：",
            "- 渠道/地区：",
            "- 价格敏感度代理变量：",
            "",
            "## 4. 实验设计",
            "- 对照组：",
            "- 试验组：",
            "- 抽样/分流：",
            "- 停止条件（反证）：",
            "",
            "## 5. 数据口径",
            "- 分母定义：",
            "- 去重规则：",
            "- 退款/拒付处理：",
            "- 时区与窗口：",
            "",
            "## 6. 上线与回滚",
            "- 灰度路径：",
            "- 监控面板：",
            "- 回滚阈值：",
            "",
            "## 7. 结论标准",
            "- 何时判定成功：",
            "- 何时判定失败：",
            "- 下一步动作：",
        ]
    )


def _tpl_cancellation_retention_prd() -> str:
    return "\n".join(
        [
            "# 取消挽留 PRD（可复制）",
            "",
            "## 1. 目标与边界",
            "- 目标：降低【取消率】或提升【挽留率】，同时不抬高【退款/投诉】",
            "- 不做：",
            "",
            "## 2. 用户分层与取消原因",
            "- 分层：新/老、使用频次、付费档位、渠道、地区",
            "- 原因收集：主动选择 + 行为信号 + 客服标签",
            "",
            "## 3. 挽留机制（按原因匹配）",
            "- 价值未兑现：引导关键任务完成 / 教学 / 默认配置",
            "- 价格不匹配：降档/暂停/延长周期/一次性优惠（写清公平叙事）",
            "- 被动失败：扣款失败修复 / 权益不可达修复",
            "",
            "## 4. 交互与文案",
            "- 取消路径长度：",
            "- 关键节点：确认页 / 权益说明 / 退出提示",
            "",
            "## 5. 指标与口径",
            "- 挽留率：",
            "- 延迟取消率：",
            "- 退款率/投诉率/差评率（护栏）：",
            "",
            "## 6. 实验与灰度",
            "- 对照与分流：",
            "- 反证条件：",
            "",
            "## 7. 风险与合规",
            "- 误导风险：",
            "- 合规要求：订阅/取消/退款展示一致性",
        ]
    )


def _tpl_payment_failure_taxonomy() -> str:
    return "\n".join(
        [
            "# 支付失败归因表（可复制）",
            "",
            "## 1. 分桶维度（必须可落地到字段）",
            "- 用户侧：余额不足 / 卡过期 / 信息错误 / 额度不足",
            "- 网络侧：issuer_decline / network_error / timeout",
            "- 验证侧：3DS_required / 3DS_failed",
            "- 风控侧：risk_block / velocity / fraud_score",
            "- 系统侧：服务异常 / 重试策略缺失 / 幂等问题",
            "",
            "## 2. 必要字段",
            "- payment_provider：",
            "- attempt_id / order_id：",
            "- amount / currency：",
            "- response_code / decline_reason：",
            "- risk_decision：",
            "- latency_ms：",
            "- retry_count / retry_result：",
            "",
            "## 3. 指标口径",
            "- 扣款成功率：成功笔数/尝试笔数（去重口径写清）",
            "- 收入漏损：失败尝试金额×可恢复率（或历史重试成功率）",
            "- 风控误杀率：被拦截中最终可成功的占比（需灰度对照）",
            "",
            "## 4. 优先级排序",
            "- 先按收入漏损排序，再按可修复性排序。",
        ]
    )


def _tpl_dispute_evidence_pack() -> str:
    return "\n".join(
        [
            "# 争议证据包结构（可复制）",
            "",
            "## 1. 订单与用户信息",
            "- 订单号 / 金额 / 时间 / 币种：",
            "- 用户标识（脱敏）/ 账号状态：",
            "",
            "## 2. 交付证据",
            "- 权益开通日志：",
            "- 使用行为日志（关键事件）：",
            "- 内容/服务交付记录：",
            "",
            "## 3. 告知与同意",
            "- 价格/周期/自动续费展示截图（版本/语言/地区）：",
            "- 条款/隐私同意记录：",
            "- 取消/退款路径说明：",
            "",
            "## 4. 客服与沟通",
            "- 工单记录：",
            "- 处理时效与结论：",
            "",
            "## 5. 风险与复盘",
            "- 争议原因分桶：",
            "- 可避免点：产品/文案/流程/风控",
        ]
    )


def _tpl_bi_metric_dictionary() -> str:
    return "\n".join(
        [
            "# BI 指标字典（可复制）",
            "",
            "## 指标条目（每个指标一行/一页）",
            "- 指标名（中文/英文）：",
            "- 业务定义（一句话，禁止空气词）：",
            "- 公式（含分母、去重、过滤条件）：",
            "- 统计粒度（user/day/order...）：",
            "- 时间窗与时区：",
            "- 口径边界（退款/拒付/取消/补单怎么算）：",
            "- 数据源（事件/表/字段）：",
            "- 依赖指标：",
            "- 常见误用：",
            "- QA 校验（用 1-2 个可复现样本验证）：",
            "",
            "## 自检清单",
            "- 分母是否稳定且可解释？",
            "- 是否存在重复计数与多端去重问题？",
            "- 是否会被活动/渠道波动误导？有没有分层对照？",
            "- 指标变化是否可能来自埋点/口径漂移？",
        ]
    )


def _tpl_launch_rollback_checklist() -> str:
    return "\n".join(
        [
            "# 上线 & 回滚清单（可复制）",
            "",
            "## 上线前",
            "- 目标指标与护栏阈值已写清：",
            "- 监控面板可用（实时/延迟标注清楚）：",
            "- 灰度策略与人群范围：",
            "- 开关/回滚路径已验证：",
            "- 客服/运营预案：",
            "- 合规检查（订阅/退款/条款一致）：",
            "",
            "## 上线中",
            "- 关键错误率/延迟：",
            "- 支付成功率/退款/投诉：",
            "- 护栏触发即回滚：",
            "",
            "## 上线后",
            "- 第 1 批领先指标复核：",
            "- 分层复盘（人群/渠道/地区）：",
            "- 输出复盘与下一步：",
        ]
    )


def _tpl_postmortem() -> str:
    return "\n".join(
        [
            "# 复盘模板（含反事实与替代解释）",
            "",
            "## 1. 结论摘要",
            "- 目标：",
            "- 结果（主要指标/护栏）：",
            "- 决策：扩量 / 停止 / 回滚 / 改造",
            "",
            "## 2. 发生了什么（事实，不要观点）",
            "- 时间线：",
            "- 数据快照：",
            "",
            "## 3. 因果链复盘",
            "- 动作是否触达：",
            "- 中间行为是否变化：",
            "- 指标是否变化：",
            "",
            "## 4. 反事实（counterfactual）",
            "- 如果什么都不做，指标自然会怎样？证据：",
            "",
            "## 5. 替代解释（至少 3 个）",
            "- 解释 1：",
            "- 解释 2：",
            "- 解释 3：",
            "- 你如何反证：",
            "",
            "## 6. 行动项",
            "- 立刻做：",
            "- 下次避免：",
            "- 指标/埋点补齐：",
        ]
    )
