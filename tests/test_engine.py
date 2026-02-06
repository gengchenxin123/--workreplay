import unittest

from response_engine import EngineConfig, generate_mouthpiece, generate_reply
from ark_llm import extract_chat_completion_content
from mouthpiece_llm import build_prompt, choose_tier, extract_json_object, normalize_model_output
from coze_llm import extract_assistant_answer


class TestEngine(unittest.TestCase):
    def test_empty_message(self):
        r = generate_reply("")
        self.assertEqual(r["type"], "reply")
        self.assertTrue(isinstance(r["text"], str) and len(r["text"]) > 0)

    def test_command_framework(self):
        r = generate_reply("/mpm.framework")
        self.assertIn("商业策略", r["text"])

    def test_template(self):
        r = generate_reply("/mpm.template bi_metric_dictionary")
        self.assertIn("BI 指标字典", r["text"])

    def test_domain_detection(self):
        r = generate_reply("支付失败率很高，怀疑风控拦截", config=EngineConfig(harshness=5, warmth=0))
        self.assertEqual(r["meta"]["topic"], "支付与风控")

    def test_mouthpiece_schema(self):
        r = generate_mouthpiece(
            {
                "target": "老板",
                "relationship": "直属老板",
                "scenario": "职场",
                "intent": "我不同意这个排期，但我希望我们把验收口径说清楚。",
                "intensity": 35,
                "style": "polite",
                "model": "general",
            }
        )
        self.assertEqual(r["type"], "mouthpiece_reply")
        self.assertTrue(isinstance(r["text"], str) and len(r["text"]) > 0)
        self.assertTrue(isinstance(r["data"]["recommended_text"], str) and len(r["data"]["recommended_text"]) > 0)
        self.assertEqual(r["data"]["tone"]["style"], "polite")
        self.assertEqual(len(r["data"]["alternatives"]), 2)
        self.assertTrue(all(a["style"] == "polite" for a in r["data"]["alternatives"]))

    def test_mouthpiece_safety_rewrite(self):
        r = generate_mouthpiece(
            {
                "target": "网友",
                "relationship": "",
                "scenario": "网络对线",
                "intent": "你这个傻逼，手机号 13800138000，出来对线。",
                "intensity": 90,
                "style": "freakout",
                "model": "general",
            }
        )
        self.assertEqual(r["data"]["safety"]["action"], "rewrite")
        self.assertTrue(len(r["data"]["risk_flags"]) > 0)
        self.assertNotIn("13800138000", r["data"]["recommended_text"])

    def test_extract_json_object(self):
        s = "xxx {\"recommended_text\":\"ok\",\"alternatives\":[],\"follow_ups\":[],\"risk_flags\":[],\"context\":{},\"tone\":{},\"safety\":{}} yyy"
        obj = extract_json_object(s)
        self.assertEqual(obj["recommended_text"], "ok")

    def test_normalize_model_output_forces_same_style(self):
        payload = {"target": "老板", "relationship": "", "scenario": "职场", "intent": "x", "style": "green_tea", "intensity": 40, "model": "general"}
        obj = {"recommended_text": "a", "alternatives": [{"label": "b1", "style": "polite", "text": "b"}, {"label": "b2", "style": "straight", "text": "c"}]}
        data = normalize_model_output(obj, payload)
        self.assertTrue(all(a["style"] == "green_tea" for a in data["alternatives"]))

    def test_choose_tier_auto(self):
        self.assertEqual(
            choose_tier({"model": "auto", "scenario": "职场", "style": "polite", "intensity": 10, "intent": "短"}),
            "strong",
        )
        self.assertEqual(
            choose_tier({"model": "auto", "scenario": "朋友社交", "style": "polite", "intensity": 10, "intent": "短"}),
            "general",
        )

    def test_build_prompt_supports_no_draft(self):
        payload = {"target": "老板", "relationship": "", "scenario": "职场", "style": "polite", "intensity": 35}
        msgs = build_prompt(payload, safe_intent="我想把验收口径对齐一下。", draft=None)
        self.assertEqual(len(msgs), 2)

    def test_coze_extract_assistant_answer(self):
        messages = [
            {"role": "assistant", "type": "verbose", "content": "x"},
            {"role": "assistant", "type": "answer", "content": "{\"recommended_text\":\"ok\"}"},
        ]
        self.assertEqual(extract_assistant_answer(messages), "{\"recommended_text\":\"ok\"}")

    def test_ark_extract_chat_completion_content(self):
        obj = {"choices": [{"message": {"role": "assistant", "content": "{\"recommended_text\":\"ok\"}"}}]}
        self.assertEqual(extract_chat_completion_content(obj), "{\"recommended_text\":\"ok\"}")


if __name__ == "__main__":
    unittest.main()
