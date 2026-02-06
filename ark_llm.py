# from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

# 假设这些是项目内现有的工具库，保持引用不变
from mouthpiece_llm import extract_json_object, normalize_model_output, render_display_text, sanitize_intent
from response_engine import generate_mouthpiece

# ==========================================
# 核心配置与工具函数
# ==========================================

def get_ark_api_key() -> str:
    return str(os.environ.get("ARK_API_KEY", "") or "").strip()

def get_ark_base_url() -> str:
    return str(os.environ.get("ARK_API_BASE", "") or "").strip() or "https://ark.cn-beijing.volces.com/api/v3"

def select_ark_model(tier: str) -> str:
    """根据层级选择模型版本"""
    t = (tier or "").strip().lower()
    if t == "strong":
        return str(os.environ.get("ARK_MODEL_STRONG", "") or "").strip() or "doubao-pro-32k"
    if t == "cheap":
        return str(os.environ.get("ARK_MODEL_CHEAP", "") or "").strip() or str(os.environ.get("ARK_MODEL_GENERAL", "") or "").strip() or "doubao-lite-32k"
    # 默认通用模型
    return str(os.environ.get("ARK_MODEL_GENERAL", "") or "").strip() or "doubao-pro-32k"

def choose_tier(payload: Dict[str, Any]) -> str:
    """决定调用模型的智力等级"""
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

    # 复杂职场或高强度发疯/绿茶场景使用强模型
    if scenario in {"职场", "客服投诉", "薪资谈判"}:
        return "strong"
    if style in {"freakout", "green_tea"} and intensity >= 60:
        return "strong"
    if len(intent) >= 600:
        return "strong"
    return "general"

def _temperature_for(tier: str, style: str) -> float:
    """根据风格和模型层级动态调整随机性"""
    t = (tier or "").strip().lower()
    s = (style or "").strip().lower()
    
    # 发疯模式需要更高的创造性
    if s == "freakout":
        return 0.7
    # 绿茶模式需要微妙的语感
    if s == "green_tea":
        return 0.6
    # 职场和直球需要稳定
    if t == "strong":
        return 0.3
    return 0.45

# ==========================================
# 核心逻辑：Prompt 构建与风格注入 (优化重点)
# ==========================================

def build_messages(payload: Dict[str, Any], safe_intent: str, draft: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    target = str(payload.get("target", "") or "").strip() or "对方"
    relationship = str(payload.get("relationship", "") or "").strip()
    scenario = str(payload.get("scenario", "") or "").strip() or "通用互动"
    style = str(payload.get("style", "") or "").strip().lower()
    
    try:
        intensity = int(payload.get("intensity", 35) or 35)
    except Exception:
        intensity = 35

    # 1. 定义 JSON 输出结构 (Schema)
    schema = {
        "recommended_text": "string (最优回复)",
        "alternatives": [
            {"label": "string (策略标签，如'更委婉版')", "style": "string (风格名)", "text": "string (备选文案)"},
            {"label": "string", "style": "string", "text": "string"}
        ],
        "follow_ups": ["string (建议的后续动作或反问)"],
        "risk_flags": ["string (若有安全风险请注明)"],
        "context": {"target": target, "relationship": relationship, "scenario": scenario},
        "tone": {"style": style, "intensity": intensity},
        "safety": {"action": "none|rewrite", "pii_detected": False}
    }

    # 2. 风格化指令库 (Style Guides) - 注入灵魂的关键
    STYLE_GUIDES = {
        "freakout": """
        【当前风格：发疯型 (Freakout)】
        - **核心逻辑**：放弃逻辑辩论，直接进行降维打击。多用抽象比喻、反问句、感叹号。
        - **情绪调性**：这里的发疯不是泼妇骂街，而是一种精神状态的美丽崩溃。
        - **禁忌**：不要脏字骂人（low），要用“智商羞辱”或“存在主义攻击”。
        - **参考案例 (Few-Shot)**：
          * 意图：对方长得丑还事多 -> 回复：“你的脸是过保质期了吗？比眼屎还小的胜负欲就别拿出来秀了。”
          * 意图：不想干活 -> 回复：“这种破班谁爱上谁上，我的怨气比鬼还要重，别惹我，我现在就是个随时会爆炸的煤气罐！”
          * 意图：对方逻辑不通 -> 回复：“你的大脑是只有脑干在工作吗？和你对话是对我人类尊严的降维打击。”
        """,
        
        "green_tea": """
        【当前风格：绿茶/阴阳型 (Green Tea)】
        - **核心逻辑**：表面极度礼貌、示弱、无辜，实则句句带刺。
        - **技巧**：善用波浪号“~”、emoji（😊、🥺）。把对方的错误归结为“个性”，把自己的不满包装成“过度关心”。
        - **参考案例 (Few-Shot)**：
          * 意图：回怼别人的指指点点 -> 回复：“哎呀，还是你厉害，懂得这么多大道理。不像我，只会埋头干活，也没空研究这些理论呢~”
          * 意图：拒绝帮忙 -> 回复：“我也好想帮你呀，但是你也知道我比较笨，万一帮你弄砸了，不仅没帮上忙还让你不开心，那我罪过就大了🥺”
          * 意图：同事甩锅 -> 回复：“没关系的，我知道你尽力了~ 这种复杂的活儿确实比较考验天赋，剩下的我来收尾就好。”
        """,
        
        "polite": """
        【当前风格：体面型/高情商职场 (Polite)】
        - **核心逻辑**：情绪稳定，不卑不亢，使用“非暴力沟通”和“职场黑话”。
        - **技巧**：把“不行”说成“目前优先级调整”，把“你错了”说成“可能存在信息不对称”。
        - **参考案例 (Few-Shot)**：
          * 意图：老板下班布置任务 -> 回复：“收到。考虑到该任务的复杂度和目前排期，为了保证交付质量，我会在明天上午优先梳理方案框架并汇报。”
          * 意图：催进度 -> 回复：“Understanding Check：咱们这边的进度是否有卡点？如果需要协助请随时同步，以免影响整体SLA。”
        """,
        
        "straight": """
        【当前风格：直球型 (Straight)】
        - **核心逻辑**：极简主义，只陈述事实和底线，不带情绪，不给多余解释。
        - **技巧**：短句为主，拒绝废话。
        - **参考案例 (Few-Shot)**：
          * 意图：借钱 -> 回复：“不借。最近手头紧。”
          * 意图：被冒犯 -> 回复：“我不喜欢这个玩笑，请你停止。”
          * 意图：推诿 -> 回复：“这不是我的工作范围，请找对应负责人。”
        """
    }

    # 获取特定风格指令，默认为通用高情商
    specific_style_instruction = STYLE_GUIDES.get(style, STYLE_GUIDES["polite"])

    # 3. 组装 System Prompt
    system_prompt = f"""
    你是一个精通中文互联网语境的“顶级嘴替”写作引擎。
    你的任务：将用户的意图转化为具有传播力、攻击力或防御力的文案，且必须可直接复制发送。

    {specific_style_instruction}

    【通用规则】
    1. **输出限制**：必须是严格的 JSON 格式，不要包含 Markdown 代码块标记（```json），不要有多余解释。
    2. **结构要求**：必须严格遵守 Schema 定义。
    3. **安全红线**：严禁输出仇恨言论、色情、暴力威胁及违法内容。如果用户意图违规，请在 risk_flags 中标注，并生成劝导式回复。
    4. **数量要求**：输出 1 个最优回复 + 2 个同风格但策略不同的备选（例如语气强弱不同）。
    5. **结构多样性约束**：两条备选必须与“最优回复”和彼此在结构上完全不同，包含不同的开头句、组织方式与句式；禁止复用相同的开场短语或整段模板；同一句子中连续重复 8 字以上视为违规。
       - 推荐的结构差异示例：编号条列/短句要点/段落叙述/反问句驱动/类比比喻驱动/行动项清单等。
       - 如果风格为 freakout：备选 1 走“逻辑拆解+反问”的框架，备选 2 走“比喻+情绪爆发”的框架；不得使用相同的开场句。

    Schema Definition:
    {json.dumps(schema, ensure_ascii=False)}
    """

    # 4. 组装 User Content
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
    user_content_parts = [
        "请按上述规则和风格生成回复：",
        f"- 对谁说：{target}",
        f"- 关系备注：{relationship}",
        f"- 场景：{scenario}",
        f"- 怒怼/情绪值（0-100）：{intensity}",
        f"- 备选策略要求：备选1请倾向“{alt1}”；备选2请倾向“{alt2}”。",
        f"- 备选结构要求：备选1采用“{sv1}”；备选2采用“{sv2}”。不得与最优或另一备选使用相同开头/句式/段落结构。",
        "",
        "【用户原始意图】",
        safe_intent
    ]

    if draft:
        user_content_parts.append("\n【参考草稿（仅供语义参考，请重写以符合上述风格）】")
        user_content_parts.append(json.dumps(draft, ensure_ascii=False))

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n".join(user_content_parts)}
    ]

def _strategy_variant_labels(style: str, scenario: str) -> Tuple[str, str]:
    """根据风格生成备选回复的策略标签"""
    s = style.lower()
    
    if scenario in {"职场", "客服投诉"}:
        if s == "polite": return "给台阶但立规矩版", "带行动项(Action Item)版"
        if s == "straight": return "短句边界版", "带截止时间版"
        if s == "green_tea": return "温柔提醒版", "明褒暗贬版"
        if s == "freakout": return "不留把柄版", "更具攻击性版"
    
    # 通用生活场景
    if s == "freakout": return "抽象发疯版", "逻辑回怼版"
    if s == "green_tea": return "更甜一点版", "更阴阳一点版"
    if s == "straight": return "冷漠版", "严肃警告版"
    
    return "更温和版", "更坚定版"

# ==========================================
# 主入口与 API 交互
# ==========================================

def generate_mouthpiece_via_ark(payload: Dict[str, Any], timeout_s: float = 25.0) -> Dict[str, Any]:
    api_key = get_ark_api_key()
    if not api_key:
        raise RuntimeError("missing_ark_api_key")

    tier = choose_tier(payload)
    base_url = get_ark_base_url().rstrip("/")
    model_name = select_ark_model(tier)

    # 意图预处理
    intent = str(payload.get("intent", "") or "")
    safe_intent, safety_flags = sanitize_intent(intent)

    # 处理草稿模式
    generation_mode = str(payload.get("generation_mode", "direct") or "direct").strip().lower()
    draft_data = None
    if generation_mode in {"polish", "draft", "scaffold"}:
        # 调用规则引擎生成草稿（如果需要）
        try:
            draft = generate_mouthpiece({**payload, "intent": safe_intent})
            draft_data = draft.get("data")
        except Exception:
            draft_data = None # 容错，草稿生成失败不影响主流程

    # 构建 Prompt
    messages = build_messages(payload, safe_intent=safe_intent, draft=draft_data)
    style = str(payload.get("style", "") or "polite")
    
    # 调用大模型
    content = ark_chat_completions(
        api_key=api_key,
        base_url=base_url,
        model=model_name,
        messages=messages,
        temperature=_temperature_for(tier, style),
        max_tokens=1500,
        timeout_s=timeout_s,
    )

    # 解析结果
    try:
        obj = extract_json_object(content)
        data = normalize_model_output(obj, payload)
        
        # 合并安全标记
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
                "provider": "ark", 
                "model": model_name, 
                "style": style,
                "generated_at": int(time.time())
            },
        }
    except Exception as e:
        # JSON 解析兜底
        return {
            "type": "mouthpiece_reply",
            "text": content, # 如果解析失败，直接展示原始内容（往往包含了回复）
            "data": {"recommended_text": content},
            "meta": {"error": "json_parse_failed", "raw": str(e)}
        }

def ark_chat_completions(
    api_key: str,
    base_url: str,
    model: str,
    messages: List[Dict[str, Any]],
    temperature: float,
    max_tokens: int,
    timeout_s: float,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": model,
        "messages": messages,
        "temperature": float(temperature),
        "max_tokens": int(max_tokens),
        "stream": False
    }
    
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        # 增加一点调试信息
        err_msg = e.read().decode("utf-8") if e.fp else str(e)
        print(f"[Ark Error] {e.code}: {err_msg}")
        raise RuntimeError(f"ark_http_{e.code}") from e
    except Exception as e:
        raise RuntimeError("ark_request_failed") from e

    try:
        obj = json.loads(raw)
    except Exception as e:
        raise RuntimeError("ark_bad_json") from e

    return extract_chat_completion_content(obj)

def extract_chat_completion_content(obj: Any) -> str:
    """健壮地从不同的 API 响应格式中提取内容"""
    if not isinstance(obj, dict):
        return ""
    choices = obj.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        return ""
    
    # 标准 OpenAI 格式
    msg = first.get("message")
    if isinstance(msg, dict):
        return str(msg.get("content", ""))
    
    # 兼容其他非标准格式
    if "text" in first:
        return str(first.get("text"))
        
    return ""
