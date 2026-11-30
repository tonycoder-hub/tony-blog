---
title: "~~让 AI 写得更快~~ 规范驱动的不是开发，而是 Review：门没变宽，前面堆多少都没用"
published: 2026-11-20
description: "写代码的边际成本趋零，验收却仍是线性人头。结合静态 PASS 漏网与假绿实证，谈人为何要站回 Loop 队首，用规范驱动 Review。"
tags: ["AI工程", "验收与测试", "Agent协作"]
series: "AI 时代的方法与验证"
featured: true
source: "ai-compiled"
---

> 本文属 **「工程实录 · 基于源码、运行日志与评审回执脱敏拆解」**。文中多环境技能审计、盲抽样缺陷统计、事务回滚测试拒收及五段式验收管道契约，均还原自可复现的真实回执，宿主机路径、账号与内部系统标识均已脱敏。

多并发 Coding Agent 普及后，代码生成的边际成本几乎归零。单名工程师挂三到五个并行工作流，日产 $10^4\text{–}10^5$ 行 diff 已很寻常；前沿模型能接下的任务时域每 3–4 个月翻倍，同等能力的单位调用成本按年维度呈数量级下降。

但代码写出来距离“可上线交付”，始终横着最后一道验收窄门。生成端靠算力指数扩容，验收端受制于线性的人类注意力与确定性验证成本。两头差出来的那一截从不算产能，纯粹是积压——**门没变宽，前面堆多少都没用。**

![窄门积压效应与人在 AI 研发 Loop 中的站位演进](/diagrams/review-narrow-gate-loop.svg)

---

## 一、窄门排队失稳与“零报错 8/10 隐性缺陷”盲抽解剖

### 1.1 排队论直觉：为何高压积压必先诱发“删验收”

将 AI 研发流水线建模为 $M/M/1$ 排队系统：设上游变更包到达率为 $\lambda = N \cdot r_{\text{gen}}$（随并发 Agent 数 $N$ 与单 Agent 速率 $r_{\text{gen}}$ 剧增），下游人工把关服务率为 $\mu$（单次 Diff 超过约 `200–300` 行有效逻辑后，人脑即退化为跳行扫读，故存在刚性上限 $\mu_{\max}$）。系统利用率定义为 $\rho = \lambda / \mu$：

$$
L_q = \frac{\rho^2}{1 - \rho} \xrightarrow{\rho \to 1^-} \infty
$$

当 $\rho \ge 1$，待审队列长度 $L_q$ 与等待延迟 $W_q$ 同时发散。真实交付里，高压积压很少促使人主动降低 $\lambda$（缩减并发、减产），反而诱发最危险的捷径——**通过删减验收环节来“伪扩容” $\mu$**。

一次十万行级别的复杂重构中，自动化验证基建尚未就绪就放开 Agent 端到端狂奔，最终暴露出极其真实的人性反应：看得懂的边缘 UI 细节被反复点测以换取掌控感；面对读不过来的十万行主干变更，大脑冒出的第一念头竟是把几项耗时门禁先关掉。复盘留下两条铁律：**可控是一种感觉，验证过要有东西证明**；今天多数团队的真实状态，正是**激进的编码，落后的测试**。

对应“可控性 × 自动化” $2\times 2$ 象限：从低可控/低自动直接向右放量，必然撞进 Verification Gap 雷区；唯一稳态路径是**先向上补齐确定性可控，再向右放量自动化**。

### 1.2 实证：10 条“零显式报错”自动化交付盲抽解剖

为校准自动化质检的真实漏检下界，我们对一批启发式报错分为 `0`（全程无显式异常、表面均完整交付）的自动化会话做了 **10 条独立盲抽**（脱敏正文哈希两两互异，零重复样本），判定分布如下：

| 判定级别 | 样本数 | 全集占比（$n=10$） | 确定性样本占比（$n=9$） | 含义 |
|---|---:|---:|---:|---|
| `POOR` | `5` | `50.0%` | `55.6%` | 存在严重事实虚构、格式违约或核心语义失真 |
| `MIXED` | `3` | `30.0%` | `33.3%` | 方向基本正确，但漏维度、算错数或归属错误 |
| `ACCEPTABLE` | `1` | `10.0%` | `11.1%` | 结论与来源一致，仅前置分析偏冗长 |
| `INCONCLUSIVE` | `1` | `10.0%` | — | 仅回传写入成功与行数，缺交付正文无法核验 |
| **实质缺陷下界** | **`8`** | **`80.0%`** | **`88.9%`** | **注：仅刻画本批盲抽，不直接外推全局** |

8 条实质缺陷（外加 1 条无法核验样本）集中落入四类隐性故障模式：

| 隐性缺陷模式 | 命中样本（脱敏） | 置信度 | 典型坏样本机理（脱敏） |
|---|---|---:|---|
| **1. 稀疏材料脑补既成事实** | `session_0020` / `0028` / `0036` / `0058` | `0.98–0.99` | 仅凭接口清单虚构“全枚举”、默认跳转、分页/缓存/降级语义与硬编码边界，写成确定事实；局部标注“推断”掩盖不了大段过度断言。 |
| **2. 存在性/行数冒充正文验收** | `session_0055` / `0054` | `0.95–0.99` | 要求输出结构化 XML，实际交付 Markdown 标题表格并凭空添加 SDK/流处理实现；另一样本仅汇报写入成功与行数，未暴露正文。 |
| **3. 维度漏检与计数自相矛盾** | `session_0029` / `0071` | `0.96–0.97` | 7 个必选维度漏掉“分页策略”与“下游依赖”却宣称全部满足；另一审查样本算错多行“缺失维度数”并捏造未经验证的函数名。 |
| **4. 匿名记录反推污染归属** | `session_0078` | `0.95` | 从匿名讨论的 `@` 对象反推提案人，热度缺少可复现口径，并将疑问句直接提升为确定结论。 |

类似静默降级在数据查询链路同样高发：一次表查询中，调用方误将过滤条件字段写成 `{"name", "operator", "values"}`（正确契约为 `{"name", "op", "val"}`），接口依然返回 `HTTP 200` 与 `success: true`，安静吐出 500 行未过滤的无关地区数据。若断言只查状态码与行数非零，整批错数会直接穿透下游。

由此得出核心翻转：**规范真正该驱动的核心环节是 Review。** 面对十万行演进，逐行读 Diff 早已失效；人把得住的是边界、契约与端到端可复现 Case。**思考可以外包，判断不可外包；判断依赖的是高保真证据链路。**

---

## 二、四组“静态 PASS 翻车”硬核技术解剖

### 2.1 外部静态 `PASS`，副环境 6 分钟静默丢失 18 个核心技能

某次多环境 Agent 技能清理涉及两套独立运行目录：主环境（`277` 技能，扫描 `primary/skills`、`shared/skills`、`.system`、`plugins`）与副环境（`274` 技能，**不扫描 `primary/skills`**）。

`23:51:47`，执行 Agent 将主环境验证通过的 **53 条禁用规则**原样写入副环境配置；此前该变更已拿到外部强模型独立审查的 **`PASS`**。写入瞬间，主环境因有 `primary/skills` 兜底维持 `277 → 277`，副环境却因其中 **18 条被禁用的桥接 stub 与 `.system` 入口恰是唯一入口**，可见技能骤降至 `256`（丢 **18 个**，含评审编排、工作流、图像与技能创建等高频能力）。18 个里仅 3 个在指令文件写了硬路径，其余 **15 个整整 6 分钟既不能显式调用、也不会被隐式路由命中**，直到 `23:57:17` 运行态探针介入并收窄为 5 条适配规则才恢复。

使用只读隔离临时 `HOME` 调用确定性渲染器（不触发模型推理）还原的三态实测如下：

| 配置时间点与状态 | 副环境可见 | 副环境丢失 | 副环境描述中位长 | 主环境可见 | 主环境丢失 |
|---|---:|---:|---:|---:|---:|
| 清理前基线 | `274` | `0` | `52` 字符 | `277` | `0` |
| `23:51:47` 照搬 53 条（外部静态 `PASS`） | **`256`** | **`18`** | `—` | `277` | `0` |
| `23:57:17` 筛选为 5 条（修后现状） | `274` | `0` | `54` 字符 | `277` | `0` |

**翻车机理**：外部审查模板内写明 *"Do not infer runtime effect beyond the supplied artifact"*，审查模型只校验了 TOML 语法、路径与回滚块，完全观测不到不同 `HOME` 的运行时目录扫描优先级差异。**红线**：一切配置/路由变更送审必须附带逐环境的确定性运行态渲染 Diff，硬断言 `CAPABILITY_LOST == 0`。

---

### 2.2 `904k → 452k → 226k` 上下文技能预算悬崖的精确算式

上述审计同时揭露出运行时技能列表的**非线性预算断崖**。主流 Agent 运行时按上下文窗口 $W$（token）的固定比例划拨技能列表字符预算 $B(W)$（例如某 CLI 运行时源码公式为 $B(W) = W \times 4 \times 1\%$）。设启用技能总数为 $N$（实测 $N=274$），头部模板固定开销为 $B_{\text{header}}$，单技能固定结构开销（名称、路径、分隔符）均值为 $h_{\text{meta}}$（约 `60–70` 字符/条），则单条描述可用字符预算为：

$$
L_{\text{avail}}(W) = \max\!\left(0,\; \frac{B(W) - B_{\text{header}}}{N} - h_{\text{meta}}\right)
$$

由于 $N \cdot h_{\text{meta}} \approx 17\text{–}18\text{k}$ 字符是不可压缩的**刚性地板**，窗口减半绝不会触发描述等比缩水：一旦 $B(W)$ 贴近该地板，描述预算瞬间塌方归零，紧接着触发整条技能静默驱逐。同一份副环境配置，仅变动 `model_context_window` 的确定性渲染实测如下：

| `model_context_window` | 可见技能 | 静默丢弃 | 列表字符 | 描述中位长 | 运行态特征 |
|---|---:|---:|---:|---:|---|
| **`904k`** | `274` | `0` | `59.7k` | **`91` 字符** | 完整无截断 |
| **`452k`（默认）** | `274` | `0` | `31.9k` | **`52` 字符** | 描述截断 `~43%`，预算恒定打满 |
| **`226k`（小窗/子代理）** | **`252`** | **`22`** | **`18.3k`** | **`2` 字符** | **悬崖雪崩：描述基本删光 + 静默丢 22 技能** |

由此暴露两个反直觉事实：第一，在 `452k` 下预算永远打满在 `31.9k` 字符，小规模去重释放的字符立刻被其他截断描述吃掉，Token 与延迟收益约等于 `0`（想在 `452k` 无截断需砍掉约 `47%` 即 100+ 技能）；第二，主代理在 `452k/904k` 下全绿的配置，一旦挂给 `≤ 226k` 子代理，运行态会瞬间退化成“光杆名字 + 丢 22 项”。在另一套 200k 窗口 CLI 运行时中，默认 `1%` 预算同样把 33 个用户技能压成纯名称（`+274` tokens），拉高预算到 `40k` 字符才恢复完整描述（`+1,903` tokens）。

---

### 2.3 断言过宽的“拿锁即报错返回 0 行”与 `t.Skip` 假绿反模式

在多子代理 TDD 交付一个 Go + PostgreSQL 三表事务写入模块时，我们连续拒收了两次全绿测试回执：

- **假绿 #1（断言过宽放过早退桩函数）**：测试目标是验证第一张主表落库后在 `after-primary-write` 触发故障时的原子回滚。检查 `store.go` 发现：函数拿锁后直接 `return errors.New("continuation not implemented")`，从未写入任何一行，也从未到达故障点。因为测试只断言了 `err != nil` 与 `rows == 0`，一个空转桩函数轻松跑出假绿！
- **假绿 #2（缺环境变量静默 `t.Skip`）**：打回重写后测试命令返回 `exit 0`，拉日志一看远端未配置 `TEST_DATABASE_URL`，集成用例直接命中 `t.Skip()`，一行没跑却体面退出 `0`。

反面假绿与防御性重构的代码对比如下：

```go
// ❌ 假绿反模式：早退桩函数 + 缺环境变量静默 Skip 均会绿灯通过
func TestAtomicRollback_FalseGreen(t *testing.T) {
    dsn := os.Getenv("TEST_DATABASE_URL")
    if dsn == "" {
        t.Skip("TEST_DATABASE_URL not set") // 陷阱 #2：未执行用例却 exit 0
    }
    db := mustOpenDB(t, dsn)
    err := NewStore(db).CreateTriplet(ctx, samplePayload())
    if err == nil {
        t.Fatal("expected error, got nil")
    }
    // 陷阱 #1：拿锁即返回 "not implemented"，从未写入却满足 rows == 0
    if got := countAllRows(t, db); got != 0 {
        t.Fatalf("expected 0 rows, got %d", got)
    }
}
```

```go
// ✅ 正确范式：Fail-Closed 环境门禁 + Failpoint 调用次数/Stage 精确匹配 + 事务内脏写取证
var errInjectedRollback = errors.New("failpoint: injected rollback")

func TestAtomicRollback_Hardened(t *testing.T) {
    dsn := os.Getenv("TEST_DATABASE_URL")
    if dsn == "" {
        t.Fatal("TEST_DATABASE_URL required: refusing silent skip")
    }
    db := mustOpenDB(t, dsn)

    var calls, dirtyRows int
    var hitStage string
    store := NewStore(db, WithFailpoint(func(ctx context.Context, tx *sql.Tx, stage string) error {
        calls++
        hitStage = stage
        if stage == "after-primary-write" {
            dirtyRows = countRowsInTx(t, tx, "accounts") // 证明主表确已写入脏行
            return errInjectedRollback
        }
        return nil
    }))

    err := store.CreateTriplet(ctx, samplePayload())
    if !errors.Is(err, errInjectedRollback) {
        t.Fatalf("unexpected error: %v", err)
    }
    if calls != 1 || hitStage != "after-primary-write" || dirtyRows != 1 {
        t.Fatalf("rollback path not exercised: calls=%d stage=%q dirty=%d", calls, hitStage, dirtyRows)
    }
    if got := countAllRows(t, db); got != 0 {
        t.Fatalf("rollback leaked %d rows", got)
    }
}
```

铁律：**断言“回滚为空”必先在事务内部证伪“确有真实写入且精准命中目标 Failpoint”；`go test -v` 中任何 `SKIP` 均按未验证（`BLOCKED`）处理。**

---

### 2.4 A/A 冒充 A/B 的评测失效与公开基准腐化

技能清理事故前曾有一份“效果不变”的 A/B 评测报告，复查后彻底失效：该评测仅在**主环境**执行——而主环境清理前后可见技能均为 `277`，仅 2 条路径少了一跳中转，实验组与对照组暴露面几乎一致，本质是用 **A/A 冒充 A/B**，真正丢 18 技能的副环境根本未入样本。

公开评测集同样会腐化。2026 年 2 月，某前沿模型实验室停用了其长期维护的代码评测集：抽审模型最常答错的 **27.6% 子集（138 题）** 发现，**至少 59.4%** 是测试本身把功能正确的答案判错（第三方折算全集**至少 16.4%** 题目已坏），且所有参评前沿模型均可背出标准答案。有效评测必须先过两道关：**（1）开跑前确定性断言各目标环境 `runtime_surface(A) != runtime_surface(B)`；（2）沉淀自己的私有百题真样题集，绝不迷信公开榜单。**

---

## 三、五段式防御性验收管道的工程实现契约

拆穿静态 `PASS` 与假绿后，人必须**站回 Loop 队首**：先把方案写成机器可校验的硬约束与指纹契约，再放 Agent 在围栏里高速迭代。

![五段式内容指纹验收管道与 226k 上下文预算断崖](/diagrams/defensive-verification-pipeline.svg)

五个串行 Fail-Closed 闸门各司其职：

1. **Gate 01 · 按把关人吞吐拆包**：单次送审收口到人类可吃透的粒度（有效逻辑 Diff `≤ 200` 行）；待审队列持续增长即收紧并发。
2. **Gate 02 · 机器硬判定前置**：类型检查、故障注入测试、多环境确定性渲染 Diff（`CAPABILITY_LOST == 0`）前置，以非零退出码硬退回，绝不设“软提醒”。
3. **Gate 03 · 审阅意见钉死内容哈希指纹**：送审前计算 `artifact_sha256` 绑定规范、Diff 与运行态清单。**文件清单不算可审对象，内容本身才算**；代码改动一处，旧 `PASS` 自动作废。
4. **Gate 04 · 独立只读多源 Quorum + Fail-Closed**：实现者严禁自审；审阅源跑在零写权限隔离沙盒，主 Agent 作为 Owner 批判吸收独立采样。普通风险 Quorum `= 2`，高风险 `= 3`，最严票胜出，有效票不足默认阻断。
5. **Gate 05 · 四态强类型出口与真样题校准**：拒收“整体还行”类自由散文，强制枚举 `PASS` / `FAIL` / `BLOCKED` / `NEEDS_HUMAN`（允许在 `PASS` 附带非阻断 `notes`）。其中 `NEEDS_HUMAN` 是正式一等出口——**自动化门禁敢上线的根本前提，在于拥有合法弃权并交给人裁决的通道**；若某管道运行半年 `NEEDS_HUMAN` 占比为 `0%`，大概率已退化成橡皮图章。同时定期拿历史真坏样本反测管道召回与误报。

### 3.1 脱敏审核契约 Schema（JSON）

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "DefensiveReviewReceiptV1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version", "reviewer_id", "readonly_sandbox",
    "artifact_sha256", "scope", "verdict",
    "verified_checks", "unverified_gaps", "required_changes", "notes"
  ],
  "properties": {
    "schema_version": { "const": "review_receipt.v1" },
    "reviewer_id": { "type": "string", "minLength": 1 },
    "readonly_sandbox": { "const": true },
    "artifact_sha256": {
      "type": "string",
      "pattern": "^[a-f0-9]{64}$",
      "description": "sha256(canonical_diff + spec + runtime_render_manifest)"
    },
    "scope": {
      "type": "object",
      "required": ["commit_sha", "target_profiles", "risk_tier"],
      "properties": {
        "commit_sha": { "type": "string", "pattern": "^[a-f0-9]{7,40}$" },
        "target_profiles": { "type": "array", "items": { "type": "string" }, "minItems": 1 },
        "risk_tier": { "enum": ["normal", "high"] }
      }
    },
    "verdict": { "enum": ["PASS", "FAIL", "BLOCKED", "NEEDS_HUMAN"] },
    "verified_checks": { "type": "array", "items": { "type": "string" } },
    "unverified_gaps": { "type": "array", "items": { "type": "string" } },
    "required_changes": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["severity", "location", "evidence", "action"],
        "properties": {
          "severity": { "enum": ["critical", "high", "medium"] },
          "location": { "type": "string" },
          "evidence": { "type": "string" },
          "action": { "type": "string" }
        }
      }
    },
    "notes": { "type": "array", "items": { "type": "string" } }
  }
}
```

### 3.2 指纹校验与 Quorum Fail-Closed 聚合实现

```python
import hashlib
import json
from dataclasses import dataclass
from typing import Iterable, Literal

Verdict = Literal["PASS", "FAIL", "BLOCKED", "NEEDS_HUMAN"]

def compute_artifact_sha256(diff_raw: bytes, spec_raw: bytes, runtime_manifest: dict) -> str:
    """将 Diff、Spec 与各环境渲染产物绑定至同一指纹；改动任一字符即翻转作废。"""
    h = hashlib.sha256()
    h.update(b"DIFF\0" + diff_raw + b"\0SPEC\0" + spec_raw)
    manifest_raw = json.dumps(runtime_manifest, sort_keys=True, separators=(",", ":")).encode()
    h.update(b"\0MANIFEST\0" + manifest_raw)
    return h.hexdigest()

@dataclass(frozen=True)
class ReviewReceipt:
    reviewer_id: str
    readonly_sandbox: bool
    artifact_sha256: str
    verdict: Verdict
    parse_ok: bool

def aggregate_quorum(
    expected_sha256: str,
    author_id: str,
    receipts: Iterable[ReviewReceipt],
    risk_tier: Literal["normal", "high"],
) -> tuple[Verdict, str]:
    quorum = 3 if risk_tier == "high" else 2
    valid: list[ReviewReceipt] = []
    seen: set[str] = set()

    for r in receipts:
        if not r.parse_ok or not r.readonly_sandbox:
            continue  # 空响应、散文解析失败或非只读源作废
        if r.reviewer_id == author_id or r.reviewer_id in seen:
            continue  # 禁止写者自审与重复计票
        if r.artifact_sha256 != expected_sha256:
            continue  # 改动一行即哈希失配，旧 PASS 作废
        seen.add(r.reviewer_id)
        valid.append(r)

    if any(r.verdict == "FAIL" for r in valid):
        return "FAIL", "valid_fail_veto"
    if any(r.verdict == "BLOCKED" for r in valid):
        return "BLOCKED", "valid_blocked_veto"
    if len(valid) < quorum:
        return "NEEDS_HUMAN", f"below_quorum:{len(valid)}/{quorum}"
    if any(r.verdict == "NEEDS_HUMAN" for r in valid):
        return "NEEDS_HUMAN", "reviewer_abstained"
    return "PASS", f"quorum_met:{len(valid)}/{quorum}"
```

### 3.3 Quorum Fail-Closed 状态决策表

| 风险等级（Quorum） | 审阅源 A | 审阅源 B | 审阅源 C | 有效计票 | 聚合结论 | 原因代码与处理 |
|---|---|---|---|---:|---|---|
| 普通（`2`） | `PASS`（指纹匹配） | `PASS`（指纹匹配） | — | `2/2` | **`PASS`** | 证据齐备，进入可控交付队列 |
| 普通（`2`） | `PASS`（指纹匹配） | 退出码 0 但空文本 | — | `1/2` | **`NEEDS_HUMAN`** | `below_quorum:1/2`，禁止降级放行 |
| 高风险（`3`） | `PASS`（指纹匹配） | `PASS`（旧指纹） | `PASS`（指纹匹配） | `2/3` | **`NEEDS_HUMAN`** | 源 B 指纹过期作废，强制转人工 |
| 高风险（`3`） | `PASS`（指纹匹配） | `FAIL`（指纹匹配） | 超时无响应 | `2/3` | **`FAIL`** | 最严原则一票否决，立即打回 |
| 高风险（`3`） | `PASS`（指纹匹配） | `BLOCKED`（缺环境） | `PASS`（指纹匹配） | `3/3` | **`BLOCKED`** | 前置验证条件未就绪 |
| 任意 | `PASS`（写者自审） | `PASS`（指纹匹配） | — | `1/2` | **`NEEDS_HUMAN`** | 自审不计票，有效源不足法定人数 |

每次对外宣称“完成”前，必须用证据答清三句话：**验证了什么（含真实命令与哈希）、尚未验证什么（显式留白，绝不为好看强行点绿）、凭什么认为可交付。** 一旦上下文走偏，立刻压缩干净现状换新会话；多 Agent 协作按通信协议与共享内存的分布式问题来治理。

---

## 四、权限边界三维分账与“明天模型强一倍”资产折旧表

### 4.1 权限边界三维分账矩阵

把**过程自动化**（整理、初筛、对照、取证）与**终审人工确认**切分清楚，按**可逆性、外部可见性、个人身份绑定**三把尺子硬分账：

| 动作类别 | 可逆性 | 外部可见性 | 个人身份绑定 | 授权边界 | 典型动作 |
|---|---|---|---|---|---|
| 沙盒探索与只读验算 | 完全可逆 | 内部不可见 | 否 | **全自动自治** | 只读检索、隔离测试、确定性渲染 Diff |
| 本地特性分支重构 | 易回滚 | 本地分支 | 否 | **围栏内自治** | 红绿单测迭代、小包重构（`≤ 200` 行） |
| 共享测试/预发变更 | 有条件可逆 | 团队可见 | 弱 | **门禁 + 预览确认** | 共享测试库迁移、预发配置切换 |
| **高危终局红线（四类）** | **不可逆/难撤回** | **公开或生产全局** | **强责任绑定** | **强制人工显式确认** | **不可逆删除、主干合并、生产发布、个人身份对外发声** |

升级叫人的规则同样全部量化，彻底消灭“涉及重要内容时”这种在赶期时必然被压扁的措辞：跨越设定文件/目录数即升档高风险 Quorum；自动核验置信度低于阈值直接转 `NEEDS_HUMAN`；同类检查连续失败 `≥ 3` 次熔断交人诊断；**抽检仅用于校准机器规则本身的误报率，生产与外部终审放行零抽检**。

### 4.2 “明天模型强一倍”资产折旧表

底层模型按季度换代，曾为旧模型写的冗长《避坑手册》，换代后一多半新模型入职自带，剩余条款反成绕路噪音，最终只能靠评测对照亲手删除。判断每一笔工程投入的铁尺只有一句：**明天模型强一倍，今天这笔投入会更值钱，还是直接变废物？**

| 工程投入类别 | 模型强一倍后走势 | 折旧/复利机理 | 沉淀策略 |
|---|---|---|---|
| **绕弱点提示词补丁 / 冗长话术手册** | **迅速归零（或负资产）** | 新模型原生具备该能力后，旧补丁变成冗余上下文与错误绕路诱导 | 定期凭评测剪枝，绝不无限堆积规则文档 |
| **强绑定旧模型的脆弱编排胶水** | **快速折旧** | 工具调用与长程规划下沉至基模，手工微步骤成为升级枷锁 | 坚持开放标准接口，保证换模即插（**接得进**） |
| **因人而异的静态总结 Skill** | **缓慢贬值** | 脱离活代码与运行态，随系统演进退化成过时幻觉源 | 优先沉淀全团队通用的只读探针与原子验证工具 |
| **可判定的业务标准与验收细则** | **持续复利升值** | “什么算对”外包不出去；模型越强越能精确执行清晰契约 | 把日常退回理由固化为逐条可判定清单 |
| **私有真实坏样本与端到端回归集** | **持续复利升值** | 公开基准会泄题腐化，真实坏样本是跨代换模唯一硬标尺 | 持续积累百条级真样题与故障注入集成用例 |
| **指纹留痕、读写分离与法定人数仲裁** | **持续复利升值** | 生成吞吐越大，合规追溯与权限隔离的边际安全价值越高 | 将 **查得回、分得开、签得住** 写进程序而非纸面 |

---

## 结语

代码生成趋近免费，交付成本却被窄门牢牢锁住。上游到达率 $\lambda$ 指数膨胀而验收服务率 $\mu$ 线性受限时，放任裸奔只会换来队列爆仓与假绿穿仓。把规范的重心从“催着 AI 写更快”拨回“用确定性证据驱动 Review”——拆小送审粒度、前置运行态渲染与故障注入、把结论钉死在 SHA-256 指纹上、尊重 `NEEDS_HUMAN` 弃权通道、守住高危终局人工红线。把窄门修扎实，前面的十倍速度才真正属于你。
