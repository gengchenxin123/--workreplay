# 互联网嘴替（Web）

一个可本地运行的 Web 小工具：用户输入“对谁说 + 想说什么 + 场景”，选择“怒怼值/嘴替风格/模型”，一键生成可复制的高质量回复（最优 + 2 个同风格备选）。

## 运行

```bash
cd pm_mouthpiece_web
python3 server.py
```

打开浏览器访问：

http://127.0.0.1:8000/

## 接入 Ark（火山方舟｜推荐）

默认不需要任何 Key：没有配置时会走本地规则引擎（稳定、可离线，但更模板化）。

如果你要用豆包模型（Ark）来生成更自然、更像真人的回复：

1) 复制环境变量示例

```bash
cd pm_mouthpiece_web
cp .env.example .env
```

2) 编辑 `.env`，填入你的 Ark Key（不要提交到仓库）

```bash
ARK_API_KEY=你的key
ARK_API_BASE=https://ark.cn-beijing.volces.com/api/v3
ARK_MODEL_GENERAL=doubao-seed-1-6-251015
ARK_MODEL_STRONG=doubao-seed-1-6-251015
ARK_MODEL_CHEAP=doubao-seed-1-6-251015
```

3) 重启服务后生效  
前端的「模型」下拉：
- 智能（自动）：根据场景/强度自动路由到通用/更强，并支持“直接生成/草稿→润色”
- 通用（快）：调用 ARK_MODEL_GENERAL
- 更强（更会写）：调用 ARK_MODEL_STRONG
- 更便宜（更模板）：调用 ARK_MODEL_CHEAP（若未配则回退到通用）

## 交互方式

- 直接输入你的场景/困惑/要汇报的内容
- 或输入指令：
  - `/mpm.framework`：8 大能力域的“最优解输出形态”
  - `/mpm.template <模板名>`：输出可复制模板（如：`/mpm.template bi_metric_dictionary`）
  - `/mpm.exec_qa <主题>`：只要老板追问清单 + 标准回答

支持的模板名：

- pricing_experiment_plan / 定价实验方案
- cancellation_retention_prd / 取消挽留PRD
- payment_failure_taxonomy / 支付失败归因表
- dispute_evidence_pack / 争议证据包结构
- bi_metric_dictionary / BI指标字典
- launch_rollback_checklist / 上线回滚清单
- postmortem / 复盘模板

## 测试

```bash
cd pm_mouthpiece_web
python3 -m unittest discover -s tests -q
```
