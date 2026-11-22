> 📄 **Deep-dive case study with metrics, highlights, and architecture**: [binbinao.github.io/resume/projects/deepdraw/](https://binbinao.github.io/resume/projects/deepdraw/)

# DeepDraw — DFM-Copilot Squad

钣金/机加工行业的图纸审核与工艺决策多 Agent 系统。

## 快速开始

```bash
# 1. 安装依赖
uv sync                          # 或: pip install -e ".[dev]"

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env，填入 OPENAI_API_KEY 等

# 3. 生成 PoC 测试图纸（PDF 不入库，首次必须先生成）
python scripts/generate_ng_drawings.py

# 4. 运行测试
pytest                     # 默认档，约 1 分钟
pytest -m slow             # 100 场景全量校验，约 3 分钟

# 5. CLI 试跑（输出报告 JSON）
deepdraw run fixtures/ng_drawings/Q235B-3mm-missing_dimension-000000.pdf

# 6. PoC 校验（默认读取 fixtures/ng_drawings/manifest.jsonl，真值完整）
deepdraw poc validate
deepdraw poc report -o poc-report.md

# 7. 检索企业工艺知识库（需先 deepdraw index）
deepdraw search "Q235B 3mm 折弯"

# 8. LangGraph Studio（可视化图结构）
langgraph dev
# 浏览器打开 https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024
```

> **CLI 说明**：`deepdraw run` 每次调用使用独立的 LangGraph thread。传入
> `--thread-id X` 可以恢复某个已有线程，但复用同一 thread 会让 state 累积
> （errors / BOM / process plan 叠加），到第 3 次后反思循环会被直接跳过。

## 项目结构

```
src/deepdraw/
  state.py        # AgentState TypedDict
  graph.py        # StateGraph 编译
  llm.py          # LLM factory
  cli.py          # typer CLI
  agents/         # 5 个 Agent
  prompts/        # 5 个 System Prompt
  tools/          # 解析 / RAG / PoC / MCP
```

## MCP 工具

`src/deepdraw/tools/mcp_server.py` 通过 FastMCP 暴露 5 个只读工具
（图纸类型检测、PDF/DXF 解析、BOM 查询、标准查询）。目前**尚未被主图调用**，
属于独立入口：

```bash
python -m deepdraw.tools.mcp_server   # stdio transport
```

## 真实数据（不足 100 张也可以开始）

没有现成的 100 张历史 NG 图纸时，不必等凑齐：先用 5–10 张真实图纸做小样本验证。
每行一条记录，缺失的真值字段留空（null / [] / 0），用宽松模式跑：

```bash
deepdraw poc validate --scenarios fixtures/ng_drawings/real_data_template.jsonl \
                      --allow-partial -o poc-validation.md
```

缺失维度在报告中记为 n/a 而不是通过，并显式警告不能据此宣称 PRD 的
「覆盖率 > 95% / 漏检降低 > 50%」——100 张真值完整的假设仍待真实数据解锁。
模板见 `fixtures/ng_drawings/real_data_template.jsonl`，完整流程见
`docs/poc-runbook.md`。合成的 100 张只做回归测试，不算真实业务验证。

## 指标语义

PoC 报告中的每个比率都只在**可评估子集**上计算，并在 `Scored / Total` 列
给出分母。`n/a` 表示该项不可评估（该维度没有真值，或分母为 0），**不代表通过**
——尤其是「什么都没检出」时精确率记为 `n/a` 而不是 1.0。

## 路线图

见 `.claude/PRPs/prds/deepdraw-dfm-platform.prd.md`

- Phase 1: 基础设施（本阶段）✅
- Phase 2: PDF/DXF 解析
- Phase 3-4: 5 Agent 真实实现
- Phase 5: Vector DB + RAG
- Phase 6: 自博弈 Reflection Loop
- Phase 7: 100 张 NG 图纸 PoC
