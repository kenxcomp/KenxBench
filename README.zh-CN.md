# KenxBench

[English](README.md) | **简体中文** · **[直观查看在线评测结果 → kenxcomp.com/benchmark](https://kenxcomp.com/benchmark)**

KenxBench 用于评估主流大模型在 Kenotex 与 KenLedger 核心产品场景中的真实表现：把用户输入的自然语言解析为待办、日程或记账草稿，将目标拆解为带日期的执行步骤，以及给出多样且可落地的头脑风暴方案。所有测试均直接调用模型厂商接口，不经过应用服务端，因此结果反映的是模型本身的能力。

> **在线可视化榜单**：访问 **[kenxcomp.com/benchmark](https://kenxcomp.com/benchmark)** 可直观查看各前沿快速模型在**价格、响应时间与准确率**三个维度上的对比图表。脱敏后的公开原始榜单数据位于 [`published/leaderboard.md`](published/leaderboard.md) 与 [`published/leaderboard.json`](published/leaderboard.json)。

## 评测套件

| 套件 | 评估目标 | 用例来源 | 评分方式 |
|---|---|---|---|
| [规划与头脑风暴](#规划与头脑风暴)（`planning/`） | 模型能否把目标拆成可执行的带日期计划，并提出 5 个不同且可用的创意？ | 本仓库内 20 个中英双语合成场景（各占一半） | 确定性规则校验、可选语义向量诊断、双人盲评 |
| [自然语言解析](#自然语言解析)（`kenotex_parse/`） | 模型能否从自然语言中准确提取条目、日期、时间与循环规则？ | 由私有 `kenotex-server` 仓库本地导出，不存入本仓库 | 按期望字段逐项打分并统计响应延迟 |
| [统一解析基准](#统一解析基准)（`benchmarks/`、`kenledger_parse/`） | 哪些前沿快速模型在准确率、速度与成本上同时满足 Kenotex 与 KenLedger 解析要求？ | 由私有后端仓库本地导出，不存入本仓库 | 同套字段级打分 + 实测千次请求成本、中位耗时与三维帕累托前沿 |

## 快速开始

需要 Python 3.10 或更高版本，仅依赖标准库。以下离线测试无需安装依赖、无需 API Key、不联网：

```bash
python3 -m venv .venv
.venv/bin/python3 -m unittest discover -s planning -t .
.venv/bin/python3 -m unittest discover -s kenotex_parse -p "test_*.py"
.venv/bin/python3 -m unittest discover -s kenledger_parse -p "test_*.py"
.venv/bin/python3 -m unittest discover -s benchmarks -p "test_*.py"
```

以下章节中的在线命令均会调用付费模型 API。

## 规划与头脑风暴

该套件的任务、评分规则与参考答案均为本仓库独立编写，不复刻 Kenotex 生产环境提示词。

| 轨道 | 用例数 | 用户场景 | 自动检查项 |
|---|---:|---|---|
| `guided` | 8 | 明确目标产出，但不知如何排序 | 每个产出恰好出现一次、前置依赖顺序正确、合法日期并落在截止日、无重复动作 |
| `open` | 4 | 只有一个总体目标 | 3–6 步、合法日期、无重复动作 |
| `brainstorm` | 8 | 想在决策前看多个候选方向 | 恰好 5 个方案，每个包含首步动作与预算内耗时，无字面重复 |

完整指标定义、人工盲评量表与方法论依据见 [评测设计指南](planning/DESIGN.md)。

### 运行单个模型

在 Shell 中设置以下环境变量后，于仓库根目录执行：

| 变量 | 说明 |
|---|---|
| `CANDIDATE_BASE_URL` | OpenAI 兼容 API 的 HTTPS 根地址（含版本前缀），需支持 `/chat/completions` 的 `temperature` 与 `max_tokens` |
| `CANDIDATE_API_KEY` | 对应 API 的密钥 |
| `MODEL` | 固定模型 ID |

```bash
mkdir -p results
# 单题冒烟测试
.venv/bin/python3 -m planning.runner --model "$MODEL" --case zh_seed_swap --repeats 1 --out results/smoke.json
# 全量 20 题 × 3 轮：共 60 次生成
.venv/bin/python3 -m planning.runner --model "$MODEL" --out results/model-a.json
```

- `--suite decompose` 仅运行 `guided` 与 `open`；`--suite brainstorm` 仅运行头脑风暴。
- `--out` 必须是新的 `.json` 文件路径，脚本会拒绝覆盖已有文件。
- 运行结束后打印摘要并写入完整报告；若有任意调用失败则以非零码退出，对比模型前请先检查错误计数。
- 完整 3 轮单模型预估成本约 US$0.14（基于设计文档中的 token 与单价假设，非实测账单）。

### 可选：语义向量诊断

附加 `--embed-model <id>` 并配置 `EMBED_BASE_URL`、`EMBED_API_KEY`，可额外计算模型输出与参考方案以及条目内部的余弦相似度。该指标不设及格线，仅作人工审阅提示。

### 双人盲评

计划是否真正可执行、创意是否真正有价值，由两位看不到模型名称的评审离线打分（不发起任何网络请求）：

```bash
# 从一个或多个运行结果生成两份独立打乱顺序的评审表
.venv/bin/python3 -m planning.review results/model-a.json results/model-b.json --prepare results/sheet-1.json results/sheet-2.json
# 两位评审分别填完分数（每维度 0–2 分）后汇总
.venv/bin/python3 -m planning.review results/model-a.json results/model-b.json --score results/sheet-1.json results/sheet-2.json
```

解读时需结合三项：自动 `contract` 合格率、两位评审得分以及两人一致性；低一致性下的微小分差不构成真实差异。

## 自然语言解析

解析脚本向模型发送与 Kenotex 服务端完全一致的系统提示词，逐字段对原始 JSON 输出打分并统计延迟。

### 1. 导出测试用例

由于用例包含生产系统提示词，不存入本公开仓库。请在本地私有 `kenotex-server` 仓库中执行：

```bash
cargo test --quiet dump_siliconflow_eval_fixtures -- --ignored --nocapture   # 输出至 /tmp/kenotex_eval_fixtures.json
```

每次服务端提示词变更后需重新导出，该文件是对应代码版本的本地快照。

### 2. 运行单厂商脚本

| 脚本 | 用途 | 配置方式 |
|---|---|---|
| `eval_candidate_models.py` | 对比任意 OpenAI 兼容宿主上的候选模型 | 必填 `DASHSCOPE_API_KEY`；可选 `DEEPSEEK_API_KEY`（`DEEPSEEK_MODEL` 覆盖模型名）；`ONLY=a,b` 按标签筛选 |
| `eval_siliconflow_models.py` | 对比硅基流动托管的候选模型 | 必填 `SILICONFLOW_API_KEY`；在脚本内修改 `MODELS` |

```bash
DASHSCOPE_API_KEY=... .venv/bin/python3 kenotex_parse/eval_candidate_models.py
SILICONFLOW_API_KEY=... .venv/bin/python3 kenotex_parse/eval_siliconflow_models.py
```

脚本会打印排名表并将完整每题输出写入 `/tmp/kenotex_candidate_results.json` 与 `/tmp/kenotex_eval_results.json`。

### 评分规则

`scoring.py` 为共用评分器。每项期望检查占 1 分，防提示词泄漏检查（`must_not_empty`）占 2 分。请求报错、JSON 无法解析或空回复均直接按对应检查失败计分，不跳过。`C3_leak_prevention_meta_question` 为硬门禁：一旦未通过则直接排至末位。

## 统一解析基准

统一调度器将 Kenotex 与 KenLedger 解析用例发送到 [`benchmarks/models.json`](benchmarks/models.json) 中的所有合规快速模型（选型硬门槛：**缓存未命中输入单价 < ¥6 / 百万 Token**，排除旗舰/Pro 及高倍率加速档），原生支持 OpenAI 兼容协议与 Anthropic Messages 协议。完整规则与指标口径见 [设计文档](benchmarks/DESIGN.md)。

想直接查看最新对比图表，请前往 **[kenxcomp.com/benchmark](https://kenxcomp.com/benchmark)**。

### 1. 初始化本地密钥文件

```bash
.venv/bin/python3 -m benchmarks.runner --init-secrets   # 创建仅本人可读(0600)的 secrets/api_keys.env
```

按需填入你拥有的厂商 Key，留空的模型会自动跳过。如果该文件被 Git 追踪、未被 `.gitignore` 忽略或权限过宽，调度器会直接拒绝运行。

### 2. 导出用例

Kenotex 用例导出方式见[上文](#1-导出测试用例)。KenLedger 用例默认读取 `/tmp/kenledger_eval_fixtures.json`（私有服务端导出器尚未合入前，先使用 `--suite kenotex_parse`）；可用 `--fixtures SUITE=PATH` 指定其他路径。

### 3. 运行评测

```bash
.venv/bin/python3 -m benchmarks.runner --suite kenotex_parse --dry-run   # 仅打印调用计划，不联网
.venv/bin/python3 -m benchmarks.runner --suite kenotex_parse             # 默认 3 轮，产生 API 费用
```

支持 `--model ID` 指定模型、`--repeats N` 调整轮次、`--case ID` 单题冒烟测试。包含提示词与原始回复的完整明细仅写入被 Git 忽略的本地 `results/` 目录。

### 4. 发布脱敏榜单

```bash
.venv/bin/python3 -m benchmarks.publish results/parse-<time>.json
```

该命令会基于指定原始结果文件重建 [`published/leaderboard.json`](published/leaderboard.json) 与 [`published/leaderboard.md`](published/leaderboard.md)。若运行不完整，或校验器检测到任何提示词文本、模型原始输出、API Key、内网地址或本地路径，将拒绝写入。可用 `--accuracy-threshold` 调整默认 85% 达标线，用 `--check` 校验已提交榜单。榜单只由命令中列出的文件重建，因此需要保留在榜单上的每个套件都要提供原始结果；旧版评测器生成的原始文件会被拒绝。

KenLedger 结果另附四项诊断指标：`intent_accuracy_pct`（意图准确率）、`field_accuracy_pct`（字段准确率）、`hallucination_rate`（用户未提及却被模型填写的比例，调用失败同样计入，越低越好）与 `strict_schema_pass_rate`（未混入其他意图字段的比例）。Kenotex 的这四项为 null。

完整字段契约见 [`published/SCHEMA.md`](published/SCHEMA.md)。

## 目录结构

```
planning/        合成规划与头脑风暴套件
  cases.json     20 个双语合成场景（该套件唯一公开数据文件）
  scoring.py     提示词、确定性检查与语义诊断
  runner.py      模型调用与分轨道报告
  review.py      双人盲评表生成与汇总
  DESIGN.md      指标、量表、依据与局限（中文）
kenotex_parse/   Kenotex 解析套件
  fixtures.py    读取 kenotex-server 导出的本地用例
  scoring.py     字段级评分器
  eval_*.py      两个单厂商对比脚本
kenledger_parse/ KenLedger 字段评分器与用例加载器
benchmarks/      统一解析基准框架
  models.json    合规快速模型目录、接入点与带来源标价
  runner.py      多厂商运行器（原始结果仅留本地）
  publish.py     从本地原始结果生成公开脱敏榜单
  sanitize.py    fail-closed 隐私与脱敏校验器
  DESIGN.md      选型规则、指标定义与限制
config/          空白 API Key 模板
published/       已发布的脱敏榜单与字段契约（供 kenxcomp.com/benchmark 读取）
```

## 禁止入库的内容

本仓库为公开仓库，而应用服务端为私有仓库，因此严格隔离：

- 模型原始输出、运行明细与评审表仅留本地。`.gitignore` 默认屏蔽全部 `*.json`，仅显式放行 `planning/cases.json`、`benchmarks/models.json` 与 `published/leaderboard.json`。
- 严禁提交任何 API Key、`.env` 文件、导出的解析用例、服务端信息或真实用户输入。
- 依赖完整运行态服务端（含后处理逻辑）的端到端评测保留在私有评测仓库中。

## 局限说明

- 规划套件为少量合成用例，用于反映模型在该类任务上的基础表现，不等同于生产提示词下的应用内表现。
- 3 轮运行可反映大致波动，但不构成全市场绝对排名。
- 盲评量表与向量诊断尚未经标注集校准，具体校准方法见设计指南。
- 解析延迟包含本机网络往返与每次新建连接耗时，请在同一次运行、同一网络环境下横向比较。
- 解析成本按短提示词公开标价计算，不含缓存或批处理折扣；发布前请核对目录中的价格日期。
- KenLedger 评分器仅做结构与字段级检查，宽松于服务端校验，准确率可视为应用内可用率的上限。
- 解析得分依赖导出的用例快照，仅在 `fixture_digest` 一致时可直接横向对比。

## 开源协议

采用 [MIT](LICENSE) 协议，覆盖本仓库的评测框架与合成规划用例。解析用例与生产提示词不属于本仓库内容，不在本协议授权范围内。
