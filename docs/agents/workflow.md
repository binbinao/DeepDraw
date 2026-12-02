# 工作流：skills 与 DeepDraw 现有流程

把 Matt Pocock skills 映射到本 repo 的 PRD/PRP 流程。`docs/agents/*.md` 是各 skill 读取的配置；本文件是日常操作规则。

## 分层

- PRD（`.claude/PRPs/prds/deepdraw-dfm-platform.prd.md`）是唯一 roadmap。
- Phase plans（`.claude/PRPs/plans/`）是已完成 phase 的归档；新工作不复制已有 phase 任务。
- Skills 是 phase 计划之下的执行层：只用于 phase 计划之外的 feature slice，或需要重新切分的 phase。
- Phase 收尾仍写 `.claude/PRPs/reports/`；`retro` 只做增量复盘并追加进对应 report，不另起文件。

## 工作单元与 issue

只有三种情况创建 GitHub issue：

1. 交给 AFK agent / subagent 的工作（`ready-for-agent`）。
2. 跨 session 的未决事项。
3. 外部 bug 或 PR。

Phase 任务与日常 todo 不镜像成 issue。

- `to-spec`：新 feature slice 的 spec 发布为 GitHub issue，labels `enhancement` + `ready-for-human`。
- 决定委派时才运行 `to-tickets`：子 issue 打 `ready-for-agent`，blocking 用 native dependencies；parent issue 保持 open。
- 不委派时，任务留在 plan 内，不生成子 issue。

## Triage

按需运行：外部 issue/PR 进入时，或把某个 issue 移到委派前。没有定期 triage。

`wontfix` 的 enhancement 才写入 `.out-of-scope/`；已实现或因 bug 拒绝的请求不写。

## 分支与 review

- 开分支：触及 `src/deepdraw/` 的行为、`AgentState` schema、prompt、依赖版本。
- 直接进 `main`：`docs/`、注释、格式化、typo。
- 分支完成后本地 `git merge --no-ff` 进 `main` 并推送；不开 GitHub PR。
- `code-review` 基线：分支上 `origin/main...HEAD`；`main` 上的小修由用户显式给出开工前 commit。
- Standards 来源：`AGENTS.md`、`pyproject.toml`、`ruff.toml`；外加 `code-review` 自带的 Fowler smell baseline。
- Spec 来源：commit message 里的 issue reference、spec issue，或 plan 文件。
- `pr` skill 暂不进入日常流程（无协作者）。

## TDD seams（预先认可）

`tdd` 只在这三类 seam 上 red→green：

1. Tool 纯函数：`extract_pdf_text`、`extract_pdf_images`、`extract_dxf_entities`、`detect_file_type`、`poc.load_scenarios`。
2. Agent node 契约：patch `deepdraw.llm.get_structured_llm`；无 key 时的 graceful degradation；返回的部分 state 形状。
3. Graph 条件边与 reducer 合并：`should_reflect`、`reflection_iterations`、`process_plan`（最新 revision）vs `process_plan_history`（累积）。

Prompt 文本与模型输出质量不做单元测试；用 `deepdraw poc validate`。测试命令仍按 `AGENTS.md`：`pytest` + `ruff check .`。

## 领域文档

- `GLOSSARY.md`：term 在讨论中确定时立即更新；新术语必须与既有 canonical term 对齐。
- `docs/adr/`：仅当决策 hard to reverse、surprising without context、且是真实 trade-off 时创建。
- 文件不存在时静默继续，不提前创建。

## 暂不适用的 skills

`migrate-to-shoehorn`、`setup-pre-commit`、`setup-ts-deep-modules`、`scaffold-exercises` 面向 TypeScript/JS 或课程材料，与本 repo 无关。其余 skills 按需使用。
