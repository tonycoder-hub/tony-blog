---
title: "别拿大池子淹死小池子：把推荐系统的分池直觉搬进个人 Agent 记忆引擎"
published: 2026-11-28
description: "从怀疑重知识库到落地 4-Pool 并发召回与三层会话胶囊，拆解个人 Agent 记忆引擎如何在 450ms 内守住精度与防劣化。"
tags: ["Agent架构", "记忆系统", "检索与排序"]
series: "个人 Agent 系统工程"
source: "ai-compiled"
featured: true
---

> **工程实录 · 基于生产检索代码、索引库统计与压测日志脱敏拆解**

多运行时编码 Agent 进入高频协作后，记忆子系统最先暴露的结构性瓶颈落在召回排序与延迟预算上。把几十条高危硬约束、约 1,900 个近期热知识切片、700 余条跨运行时活跃会话，以及包含 **39,999 份历史文档、274,088 个切片**的冷归档直接压进同一个全文或向量库做全局 Top-K，结果几乎必然失真：一条刚刚确立的工程红线词频极低，在 27 万切片的逆文档频率（IDF）与高频日志噪声挤压下，排名往往跌出前 40，根本进不了模型上下文窗口。

这一现象与大规模推荐系统的召回困境同构：将 100 个高信噪比精选标的直接丢进亿级商品池做单路粗排，小池必然被大池稀释。本文基于一套已长期运行在 Apple Silicon 本地主机上的个人 Agent 记忆引擎生产源码（SQLite FTS5 + 本地 GPU Cross-Encoder + 异步冷归档联邦），逐层拆解其底层表结构、4-Pool 并发编排与配额融合算法、`WITHOUT ROWID` 冷启动分词优化、三层会话胶囊的 `0x0A` 换行 Byte 偏移流式点查，以及面向知识库腐化的确定性治理规则。

---

## 一、存储边界与 SQLite 增量索引 Schema

### 1.1 写入边界：四层物理分离

知识库只面向 Agent 消费，其存储前提必须严守一条硬边界：**凡是可通过命令行从实时代码仓、Git HEAD、本地配置或在线接口直接读取的易变事实，一律禁止做静态沉淀。** 记忆引擎仅保留代码库中无法反推的四类信息，并在写端执行四层物理分离：

1. **短期任务交接**：严格使用 Session ID + Tier 1 压缩胶囊流转，禁止将一次性过程流水账写入长期项目摘要。
2. **长期项目演进**：采用追加式时间线日志（`log.md`），禁止用单行最新进展覆写包含多节背景的结构化 `summary.md`。
3. **跨任务验证规则**：经过多次任务复验的硬边界，升格至仓库级或全局 `CONSTRAINTS.md` / `DECISION_PRINCIPLES.md`，进入 Pool 0 确定性直查层。
4. **历史冷归档**：按时间切线冻结为只读不可变库，严禁回灌进热知识库制造“二手回声”。

### 1.2 增量指纹与双表 FTS5 Schema

早期尝试复用外部代码搜索引擎索引高频追加的 JSONL 会话日志，由于非 Git 目录缺乏增量变更追踪，触发了约 **17 GiB/天** 的磁盘写放大。重构后底层收敛为单文件 SQLite（实测索引库体积 **26.35 MB**，承载 1,921 条热知识切片与 723 条多运行时会话投影），核心 Schema 如下（脱敏自 `indexer.py`）：

```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous  = NORMAL;
PRAGMA temp_store   = MEMORY;

CREATE TABLE file_fingerprints (
    source_key TEXT PRIMARY KEY,
    mtime_ns   INTEGER NOT NULL, -- 多文件实体按 mtime_ns 异或 + size 求和判脏
    size       INTEGER NOT NULL,
    indexed_at REAL NOT NULL
);

CREATE TABLE kb_docs (
    doc_id TEXT PRIMARY KEY, source_key TEXT NOT NULL, kind TEXT NOT NULL,
    entity_id TEXT NOT NULL, title TEXT NOT NULL, subtopic TEXT NOT NULL,
    tier INTEGER NOT NULL, importance TEXT NOT NULL, relevance INTEGER NOT NULL,
    updated_ts REAL NOT NULL, aliases TEXT NOT NULL, tags TEXT NOT NULL,
    raw_snippet TEXT NOT NULL
);
CREATE INDEX idx_kb_docs_source ON kb_docs(source_key);
CREATE VIRTUAL TABLE kb_fts USING fts5(
    doc_id UNINDEXED, title_tok, meta_tok, body_tok,
    tokenize = 'unicode61 remove_diacritics 1'
);

CREATE TABLE sessions (
    session_key TEXT PRIMARY KEY, -- "{provider}:{session_id}:{sha1(path)[:10]}"
    session_id TEXT NOT NULL, provider TEXT NOT NULL, path TEXT NOT NULL,
    project TEXT NOT NULL, git_branch TEXT NOT NULL, mtime_ns INTEGER NOT NULL,
    size INTEGER NOT NULL, turn_count INTEGER NOT NULL,
    first_prompt TEXT NOT NULL, last_conclusion TEXT NOT NULL,
    projection_version INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_sessions_mtime ON sessions(mtime_ns DESC);
CREATE VIRTUAL TABLE sessions_fts USING fts5(
    session_key UNINDEXED, header_tok, intents_tok, body_tok,
    tokenize = 'unicode61 remove_diacritics 1'
);
```

该设计在写入与更新路径上包含三个关键工程细节：

- **实体粒度分级（`tier`）**：索引阶段直接按信息密度赋予结构锚点——项目摘要 `100`、主题二级子节 `95`、语音纪要 `90`、全文转写 `84`、文档 `85`、项目时间线 `75`、群聊摘要 `60`、原始日消息切片 `35`。
- **事务级投影切换与实时 Tail Overlay**：单会话更新包裹在 `SAVEPOINT session_projection` 内，确保旧键清理与新投影插入原子完成；查询入口在读取前附带一个硬限 **40 ms / 最多 3 个脏文件** 的 `mtime_ns` 增量覆写层（`_live_overlay_sessions`），彻底消灭定时任务 15 分钟刷新周期内的检索盲区，同时避免读路径被大批量变更拖死。
- **中英文双阶段查询规划**：SQLite 默认 `unicode61` 不支持中文切词。索引器在入库前对所有中文连续串生成重叠 2-gram（长度 `<=4` 保留全词），查询侧将四字复合词拆为 `[0:2] + [2:4]`（如 `沙箱权限` 拆成 `沙箱` 与 `权限`），再结合静态领域同义词表与动态加载的实体 `aliases`，先执行全概念合取的 `strict_fts`（模式权重 `1.0`）；仅当候选不足 `max(limit*2, 16)` 时降级补充析取式 `relaxed_fts`（模式权重 `0.72`）。

---

## 二、4-Pool 并发编排、分数融合与 350ms 软超时熔断

围绕端到端 **450 ms** 硬 SLA，召回引擎将数据源拆为四个物理、配额与超时边界完全独立的池子：

![4-Pool 并发召回流水线与三层会话胶囊防劣化闭环](/diagrams/memory-four-pool-pipeline.svg)

### 2.1 并行流水线与 350ms 软超时熔断

在 `search_four_pool()` 入口，`t0` 时刻立刻在守护线程（`daemon=True`）发起 Pool 3 冷归档服务的本地 HTTP 查询（`POST /api/context`），使其完整重叠于主线程的 Pool 0 / Pool 1 / Pool 2 SQLite 检索与本地 GPU Cross-Encoder 精排过程。精排结束后，主线程仅等待剩余预算 `remaining = max(0.0, 0.35 - (now - t0))`；若冷归档尚未返回，立刻触发 `SoftTimeoutCircuitBreaker` 熔断降级，放行前三池结果。

核心并发编排与配额保底逻辑如下（脱敏精简自 `recall.py`）：

```python
def search_four_pool(query, cwd="", limit=12, hot_hours=72, cold_timeout=0.35):
    t0 = time.monotonic()
    cold_box, cold_done = {"res": None}, threading.Event()

    def _run_cold():
        cold_box["res"] = query_cold_archive(query, limit=6, timeout=cold_timeout)
        cold_done.set()

    # Pool 3 在守护线程起飞，与本地 SQLite + GPU 精排并行重叠
    threading.Thread(target=_run_cold, daemon=True).start()

    with open_readonly_db() as conn:
        _, _, concepts = build_fts_queries(query)
        pool0 = recall_pool0_constraints(conn, query, concepts, cwd=cwd, k0=4)
        p0_ids = {it["doc_id"] for it in pool0 if it.get("doc_id")}
        pool1_kb = recall_pool1_kb(conn, query, k1_kb=8, exclude_doc_ids=p0_ids)
        pool1_hot = query_sessions(conn, query, since_ts=time.time() - hot_hours * 3600, limit=4)
        hot_keys = {it["session_key"] for it in pool1_hot}
        pool2 = query_sessions(conn, query, since_ts=0.0, limit=8, exclude_keys=hot_keys)

    # 单批次紧凑 GPU 精排（<=12 条 × 360 字符，硬超时 320ms）
    batch = pool1_kb[:5] + pool1_hot[:3] + pool2[:4]
    probs = gpu_reranker.score_pairs(query, [x["passage"][:360] for x in batch], timeout=0.32)
    if probs is not None:
        rrf_fuse(batch, probs)
        seen = {id(x) for x in batch}
        for it in pool1_kb + pool1_hot + pool2:
            if id(it) not in seen:
                it["final_score"] = round(it["lexical_score"] * 0.55, 4)
        for lst in (pool1_kb, pool1_hot, pool2):
            lst.sort(key=lambda x: -x["final_score"])

    # 350ms 软超时熔断汇合
    remaining = max(0.0, cold_timeout - (time.monotonic() - t0))
    if not cold_done.is_set() and remaining > 0:
        cold_done.wait(timeout=remaining)
    pool3 = normalize_cold(cold_box["res"], k3=6) if (cold_done.is_set() and cold_box["res"]) else []
    return quota_merge(pool0, pool1_kb, pool1_hot, pool2, pool3, limit=limit)
```

### 2.2 词法初排、RRF 融合与配额保底推导

精排前的词法初排分数并非裸 `bm25()`，因为 SQLite FTS5 返回的 `bm25()` 为负值（越负代表匹配越好），且跨池量纲不可直接相加。引擎先将其经 Sigmoid 映射至 `(0, 1)`，再叠加结构层级、重要性、时效衰减与概念覆盖度：

$$
\text{bm25\_norm} = \frac{1}{1 + \exp\left(\text{clamp}(0.45 \cdot \text{bm25}_{\text{raw}} + 1.0,\,-20,\,20)\right)}
$$

$$
S_{\text{lex}} = \text{bm25\_norm} \cdot w_{\text{mode}} \cdot \left(0.45 + 0.75 \cdot \frac{\text{tier}}{100}\right) \cdot w_{\text{imp}} \cdot w_{\text{rel}} \cdot \left(0.75 + 0.35\,e^{-\Delta t / T_{1/2}}\right) \cdot w_{\text{exact}}
$$

其中：`kb_fts` 三列 BM25 字段权重为 `(title=4.0, meta=2.5, body=1.0)`；`sessions_fts` 为 `(header=3.0, intents=2.0, body=1.0)`；重要性系数 `P0=1.35 / P1=1.18 / P2=1.0 / P3=0.78`；时效半衰期 $T_{1/2}$ 对热知识库取 `45` 天、对会话取 `21` 天；标题精确命中加权 `1.45x`。同时，单一实体进入精排前执行硬去重（`topics` / `projects` 最多保留 2 个切片，其余实体仅留 1 个），杜绝某份超长文档垄断全部精排槽位。

进入本地 GPU Cross-Encoder（常驻 `mmarco-mMiniLMv2-L12-H384-v1`）后，客户端通过二进制协议（`<u2` 长度数组 + `<i4` Token ID 矩阵，响应 `<f4` logit 数组）走回环端口打分，避免 JSON 序列化大矩阵的 CPU 开销。精排结果采用 **倒数排名融合（RRF, $k=18$）+ 校准概率 + 层级锚点** 计算最终分：

$$
S_{\text{final}} = 10 \cdot \left(\frac{0.45}{18 + r_{\text{lex}}} + \frac{0.55}{18 + r_{\text{sem}}}\right) + 0.65 \cdot \sigma(\text{logit}_{\text{gpu}}) + 0.12 \cdot \frac{\text{tier}}{100}
$$

即便完成了分池打分，若合并阶段退回全局排序，Pool 3 的高词频老归档仍可能挤占 Pool 1 热知识。因此合并器 `quota_merge()` 采用**三段式配额保底**：

```python
def quota_merge(p0, p1_kb, p1_hot, p2, p3, limit):
    out, selected, used = [], [], set()
    key = lambda it: (it.get("pool"), it.get("doc_id") or it.get("session_key") or it.get("id"))

    # 1. Pool 0 100% 强制置顶，永不参与下层分数竞争
    for it in p0:
        if len(out) < limit and key(it) not in used:
            used.add(key(it)); out.append(it)
    rem = max(0, limit - len(out))

    # 2. 按池保底预留席位（抗大池淹没）
    quotas = [
        (p1_kb,  min(len(p1_kb),  max(2, rem // 3))),
        (p1_hot, min(len(p1_hot), 2 if rem >= 6 else 1)),
        (p2,     min(len(p2),     2 if rem >= 6 else 1)),
        (p3,     min(len(p3),     2 if rem >= 8 else (1 if rem >= 4 else 0))),
    ]
    for pool_list, q in quotas:
        taken = 0
        for it in pool_list:
            if taken >= q or len(out) + len(selected) >= limit:
                break
            if key(it) not in used:
                used.add(key(it)); selected.append(it); taken += 1

    # 3. 剩余席位跨池按 final_score 公平竞争，仅重排非 Pool 0 项
    leftover = sorted((it for it in p1_kb + p1_hot + p2 + p3 if key(it) not in used),
                      key=lambda x: -x.get("final_score", 0.0))
    for it in leftover:
        if len(out) + len(selected) >= limit:
            break
        used.add(key(it)); selected.append(it)
    selected.sort(key=lambda x: -x.get("final_score", 0.0))
    return (out + selected)[:limit]
```

对于 Pool 0 自身，为防止“置顶特权”演变为“噪声特权”，精选池（`select/`）条目在命中前施加概念覆盖门禁：除非命中完整短语，否则多概念查询必须满足概念覆盖率 $\text{cov} \ge 0.5$ 才允许进入置顶队列。

---

## 三、冷启动分词延迟剖析：从 200–300ms 到 `<5ms` 的 `WITHOUT ROWID` B-Tree

在本地 CLI 形态的检索工具里，每次调用都会拉起新的 Python 进程。将本地 GPU Cross-Encoder 接入后，性能剖面暴露出一个反直觉瓶颈：**GPU 前向推理本身仅需 50–90 ms，真正的延迟黑洞竟在客户端分词冷启动。**

原因在于多语言 Cross-Encoder（XLM-R 架构）对应的 `tokenizer.json` 体积高达 **16.29 MB**，包含 **250,002** 条 SentencePiece Unigram 词表项。在每次短生命周期 CLI 调用中：
- 仅执行一次原生 `json.loads()` 解析该文件，实测即耗掉 **101.8 ms**；
- 若进一步构建内存字典 / Trie 树或初始化重量级第三方分词器绑定，冷启动总开销直接飙升至 **200–300 ms**，单单分词初始化就吃掉 450 ms 总预算的一半以上。

优化方案放弃在进程启动时全量反序列化词表，改由首次构建时将 `tokenizer.json` 编译为一张只读 **SQLite `WITHOUT ROWID` 聚簇索引表**（实测文件体积仅 **7.5 MB**，250,002 行，`max_len=16`，通过 `src_mtime` 校验并采用临时文件 + `os.replace` 原子切换）：

```sql
CREATE TABLE vocab (
    piece TEXT PRIMARY KEY,
    id    INTEGER NOT NULL,
    score REAL NOT NULL
) WITHOUT ROWID;
```

选择 `WITHOUT ROWID` 具备明确的存储引擎收益：标准 SQLite 表在 `TEXT PRIMARY KEY` 上需要维护一棵独立的二级索引 B-Tree（`piece -> rowid`），再回表查主 B-Tree 取 `(id, score)`，带来双倍页面寻址与额外体积；启用 `WITHOUT ROWID` 后，`(id, score)` 直接内联存放在以 `piece` 为键的聚簇 B-Tree 叶子页中，OS Page Cache 命中后单次按键查询几乎零随机 I/O。

编码阶段，客户端实现零外部依赖的精确 **SentencePiece Unigram Viterbi 动态规划**：对输入做 NFKC 归一化并按 Metaspace（`▁`）预切分，一次性枚举所有长度 `<= max_len` 的候选子串，按 400 参数分批发出 `SELECT piece, id, score FROM vocab WHERE piece IN (...)` 填充进程内 `_cache`，随后在内存完成 $O(N \cdot L)$ 的最长对数似然路径回溯（未命中单字符回退 `UNK_ID` 并罚分 `-20.0`）：

```python
def encode_text(self, text, max_tokens=256):
    norm = " ".join(unicodedata.normalize("NFKC", text).split())[: max_tokens * 4]
    chunks = ["\u2581" + w for w in norm.split(" ") if w]
    cands = {ch[i:j] for ch in chunks
             for i in range(len(ch))
             for j in range(i + 1, min(len(ch), i + self.max_len) + 1)}
    self._lookup_many(cands)  # 400 参数分批查 WITHOUT ROWID 聚簇索引

    ids = []
    for ch in chunks:
        n = len(ch)
        best_sc, prev, tok = [-1e18] * (n + 1), [0] * (n + 1), [UNK_ID] * (n + 1)
        best_sc[0] = 0.0
        for i in range(n):
            matched = False
            for j in range(i + 1, min(n, i + self.max_len) + 1):
                hit = self._cache.get(ch[i:j])
                if hit is not None:
                    matched = True
                    if best_sc[i] + hit[1] > best_sc[j]:
                        best_sc[j], prev[j], tok[j] = best_sc[i] + hit[1], i, hit[0]
            if not matched and best_sc[i] - 20.0 > best_sc[i + 1]:
                best_sc[i + 1], prev[i + 1], tok[i + 1] = best_sc[i] - 20.0, i, UNK_ID
        seq, cur = [], n
        while cur > 0:
            seq.append(tok[cur]); cur = prev[cur]
        ids.extend(reversed(seq))
        if len(ids) >= max_tokens:
            return ids[:max_tokens]
    return ids
```

同机冷启动实测对比：解析原始 16.29 MB `tokenizer.json` 仅反序列化即耗时 **101.8 ms**（含构建数据结构约 **200–300 ms**）；改用 7.5 MB `WITHOUT ROWID` SQLite 词表后，冷开只读库并完成一条双语 `(query, passage)` 46-token 完整 Viterbi 编码总计仅需 **1.43 ms**，稳定压进 `<5 ms` 预算。

---

## 四、三层会话胶囊与 `0x0A` 换行 Byte 偏移流式点查

编码 Agent 的原始会话日志（JSONL / `.jsonl.zst`）动辄数 MB，其中超过 95% 体积被重复注入的系统提示词围栏、冗长工具输出、Base64 载荷与探索期报错占据。将其直接塞回上下文窗口既昂贵又破坏信噪比。

记忆引擎在会话层实现了**三层渐进式下钻架构（Session Capsule Tier 1 / 2 / 3）**：

- **Tier 1（高压缩意图与结论胶囊）**：正则剥离系统提示词注入块与超大 Base64，保留首尾各最多 10 轮用户意图（保因果链）、中点检查点（Midpoint Checkpoint）、最终结论、改动文件清单、PR 引用与工具调用分布。日常召回与跨会话交接默认仅消费 Tier 1。
- **Tier 2（结构化交互骨架）**：按 `[S000 L12 USER timestamp]` 输出全流程事件序列，折叠思考链，将超长 `tool_result` 截断为 160–180 字符预览并附加 `len + sha256[:8]` 校验指纹，用于快速定位异常发生的确切扇区编号（`sector`）。
- **Tier 3（`0x0A` 物理 Byte 偏移流式点查）**：解析 JSONL 时，按每个 `0x0A` 换行符累加记录逻辑 Byte 偏移 `(sector, line_no, offset, length)`。当需要回溯某条完整报错堆栈或原始工具回执时，依据 `offset` 直接精确定位；针对 Zstandard 压缩归档（`.jsonl.zst`），通过子进程管道流式解压并按 `1 MiB` 块跳过前序偏移，读完目标扇区立刻 `terminate()` 终止解码进程，**全程零明文副本落地磁盘**。

核心流式解压与偏移点查实现如下（脱敏自 `capsule.py`）：

```python
@contextlib.contextmanager
def open_transcript(path, partial=False):
    """读取 JSONL 原始 Byte 流；.jsonl.zst 管道流式解码，严禁落盘明文副本。"""
    p = Path(path)
    if p.suffix != ".zst":
        with p.open("rb") as src:
            yield src
        return
    with subprocess.Popen(["zstd", "-qdc", "--", str(p)],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            yield proc.stdout
        finally:
            proc.stdout.close()
            if partial and proc.poll() is None:
                proc.terminate()
            rc = proc.wait()
            if not partial and rc != 0:
                raise OSError(f"truncated zstd transcript: {p}")

def read_tier3_sectors(path, picked_events, compressed=False):
    """基于 0x0A 物理 Byte 偏移精准回溯原文（未压缩 JSONL 为 O(1) seek，<5ms）。"""
    out = []
    with open_transcript(path, partial=True) as f:
        pos = 0
        for ev in picked_events:
            if compressed:
                skip = ev["offset"] - pos
                while skip > 0:
                    buf = f.read(min(skip, 1024 * 1024))
                    if not buf:
                        raise OSError("transcript mutated during read")
                    skip -= len(buf)
            else:
                f.seek(ev["offset"])
            raw = f.read(min(ev["length"], 16384)).decode("utf-8", errors="replace").strip()
            pos = ev["offset"] + min(ev["length"], 16384)
            out.append((ev["sector"], ev["line_no"], ev["offset"], raw))
    return out
```

生产环境下多类真实会话的 Tier 1 压缩实测数据如下：

| 样本类型 | 原始 JSONL 逻辑体积 | Tier 1 胶囊体积 | 体积压缩比 | Tier 3 原文回溯耗时 |
| --- | ---: | ---: | ---: | ---: |
| 超长跨模块排障会话（典型极值） | `7.77 MB` | `6.5 KB` | **99.92%** | `< 5 ms`（`f.seek`） |
| 检索引擎三轮压测优化会话（178 次工具调用） | `4.40 MB` (`4,617,338 B`) | `3.1 KB` (`3,207 B`) | **99.93%** | `< 5 ms`（流式免落盘） |
| 容灾架构搭建与演练会话（102 次工具调用） | `2.82 MB` (`2,953,906 B`) | `4.1 KB` (`4,208 B`) | **99.86%** | `< 5 ms`（流式免落盘） |
| 隧道脑裂故障排查会话（101 次工具调用） | `2.45 MB` (`2,573,620 B`) | `2.1 KB` (`2,176 B`) | **99.92%** | `< 5 ms`（流式免落盘） |
| 常规短交互会话（5–15 轮） | `120–480 KB` | `2.5–6.0 KB` | **95.0%–98.8%** | `< 2 ms` |

---

## 五、知识库腐化的三大生产 Badcase 与确定性治理

运行满一个月后，记忆系统暴露出比“召回不到”更隐蔽的失效模式：**检索耗时稳定达标，返回的却是高置信度的过期或噪声片段。** 线上排障收敛出三类高频 Badcase，全部采用确定性索引与巡检代码拦截，拒绝依赖模型 Prompt 自行甄别。

### 5.1 Badcase 1：早期进度挤掉最终结论

在一次真实质检查询复盘中，包含最终结果（“16/16 成品已生成 / 第 5/5 步”）的回复已经进入候选集，但因为该回复未重复提及开头两轮里的项目缩写，在段落重排时被前期的 8 条排查草稿活活挤出前排。

确定性解法从写入投影阶段改写采样分布：
1. 项目时间线 `log.md` 入库切片前执行**行级倒序（`log_lines.reverse()`）**，保证最新里程碑优先进入靠前切片与摘要预览。
2. 长会话超过 20 轮助手输出时，放弃均匀采样，改为**尾重采样（前 5 轮 + 中段 5 轮 + 末尾 10 轮）**，使最终拍板结论占据一半索引预算。
3. 结合 `tier` 锚点（摘要 `100` vs 时间线 `75` vs 原始消息 `35`），确保提炼结论在 RRF 阶段具备稳定结构优势。

### 5.2 Badcase 2：20k Token 截断悬崖

下游读取单篇主题文档（`topics/*/summary.md`）时存在 **20,000 token** 的硬窗口上限。工程师习惯前置铺垫背景、文末追加结论，一旦文档跨过 20k 截断线，最关键的近期决议会在静默截断中直接蒸发。

系统采用三道防线消除悬崖效应：
1. **对齐服务端的精确 Token 估算器**：按 ASCII 字符 `0.5` token、非 ASCII（中文）`1.25` token 的整数向上取整公式 `est_tokens()` 实时核算。
2. **按 `## ` 二级标题语义切片**：索引器通过 `_split_topic_sections()` 将每篇长主题拆成独立的 `topics/<slug>#sN` 行（统一 `tier=95`），即使整篇总长度逼近 20k，文末新增的结论子节仍拥有独立的倒排条目与精排机会。
3. **双阈值巡检预警**：后台 Gardener 在 `>= 14,500` token 发出预防告警，在 `>= 19,500` token 触发高危扣分（`-10` 分），推动超长主题拆分。

### 5.3 Badcase 3：探针与自动化测试会话污染

定时连通性验证、标题生成助手、烟雾测试会话（典型特征：`turns <= 3` 且包含 `"请只回复 OK"` / `"smoke test"` / `"title helper"`）往往高频浓缩了系统关键词，极易在 BM25 中拿到异常高分。

除检索期直接对命中规则的短探针会话施加 **`0.45x` 确定性降权** 外，系统通过后台常驻守护进程运行幂等自愈巡检器（**KB Gardener**，每 15 分钟只读体检打 0–100 健康分，每日凌晨自动执行安全自愈），严格执行不删真实业务实体的非破坏性规则：

```python
PROBE_RE = re.compile(r"(?:只读验收|请只回复\s*OK|reply\s+ok\s+only|title helper|smoke test)", re.I)

def est_tokens(text: str) -> int:
    """与服务端读取预算完全一致的零依赖 Token 估算（ASCII=0.5, CJK=1.25）。"""
    return (sum(2 if ord(ch) < 128 else 5 for ch in text) + 3) // 4

def session_lex_score(raw_bm25, mode_w, mtime_s, turns, first_p, last_c):
    bm25_norm = 1.0 / (1.0 + math.exp(max(-20.0, min(20.0, raw_bm25 * 0.45 + 1.0))))
    rec_w = 0.75 + 0.35 * math.exp(-max(0.0, (time.time() - mtime_s) / 86400.0) / 21.0)
    probe_w = 0.45 if (turns <= 3 and PROBE_RE.search(first_p + " " + last_c)) else 1.0
    return bm25_norm * mode_w * rec_w * probe_w
```

幂等自愈（`heal --apply`）同步覆盖五类确定性漂移：修正历史连接器身份字段错配、合并括号别名克隆主题（如 `X（A、B）→ X` 并原子重写 `points.json`）、剥离项目摘要中的双 H1 标题、按严格白名单屏蔽 P3 营销自动化邮件发件人，以及清理超过 24 小时的临时胶囊导出文件并增量刷新 FTS5。

---

## 六、零 LLM Token「史官法」预演简报与全链路量化基准

### 6.1 确定性四段式预演流水线

在 4-Pool 引擎之上，系统封装了一条**零 LLM Token** 的确定性预演简报流水线，核心结构严格锚定以下公式：

> **现状 = 过去基线（Baseline）+ 近期事件（Recent Delta）→ 现状推论与张力 → 3–5 个非引导式核验问题**

执行过程分为两阶段：
- **Stage 1（4 路并行采证，`ThreadPoolExecutor(max_workers=4)`）**：并行拉取 ① 4-Pool 联合召回与 `<5 ms` 显式 `--person`/`--project` 锚点直查；② 只读跨机任务胶囊库（`remote_session_capsules` + 派发账本）；③ 本地控制面 Hub 活跃会话列表（按 `(machine_id, session_id)` 关联标红此刻 `IN-FLIGHT` 工作）；④ 可选本地消息缓存（严格 `<=1.2s` 超时跳过）。
- **Stage 2（确定性张力侦测与问题生成，`<20 ms`，0 Token）**：将 Pool 0 与结构化热知识归入基线、72h 热会话/录音纪要/在途分支归入近期增量，通过正则与状态机显式检测四类张力——**基线仍标“待验收/阻塞”而近期会话声称“已完成”的时间差张力**、多活跃会话并发改同一主题的分支冲突风险、跨机胶囊离线同步盲区、以及 Pool 3 超时降级提示；末段锚定具体文档标题、分支名与 PR 号，生成 **3–5 个开放式、非引导式核验问题**（严禁生成诱导确认的“是不是已经完成了？”）。

### 6.2 全链路量化基准汇总

下表汇总了该引擎在冷归档三轮性能迭代、本地分词器改造以及 4-Pool 现网实测中的关键指标（单机 Apple Silicon 桌面主机，索引规模：热库 `1,921` 切片 + `723` 多运行时会话；冷归档 `39,999` 文档 / `274,088` 切片）：

| 测量维度 / 子阶段 | 优化前 / 基线表现 | 优化后 / 现网实测 | 关键工程归因 |
| --- | --- | --- | --- |
| **冷归档单路检索**（同机 3 轮 108 次未缓存） | 中位 `143 ms` / P95 `292 ms`（`<200ms`: 83/108） | **中位 `127 ms` / P95 `253 ms`**（`<200ms`: **96/108**） | 合并 FTS 分段 + GPU 候选按长度分批评分 + HTTP 连接复用 |
| **冷归档正式入口**（12 个新问法未缓存） | 中位 `179 ms` / P95 `343 ms`（`<200ms`: 7/12） | **中位 `134 ms` / P95 `271 ms`**（`<200ms`: **9/12**） | 同上；12 道独立事实题 Top-3 命中率由 `11/12` 升至 **`12/12`** |
| **冷归档会话+文档联合检索** | 中位 `248 ms` | **中位 `221 ms`** | 关键词召回中位耗时由 `36 ms` 降至 **`19 ms`** |
| **分词器进程冷启动**（250,002 词表） | `200–300 ms`（裸 JSON 解析即 `101.8 ms`） | **`1.43 ms`**（稳定 `<5 ms`） | 16.29 MB JSON 编译为 7.5 MB SQLite `WITHOUT ROWID` B-Tree |
| **Pool 0（硬约束 + 精选小池）** | 混入大池常跌出 Top-40 | **`1–2 ms`**（100% 置顶保底） | 物理隔离 + 概念覆盖门禁（`cov >= 0.5`） |
| **Pool 1（热知识 + 72h 热会话）** | — | **`9–18 ms`** | WAL + FTS5 双阶段规划 + `40 ms` 实时 tail overlay |
| **Pool 2（全量本地多运行时会话）** | — | **`1–2 ms`** | 索引投影限幅 `<=32 KB/会话` + `mtime_ns DESC` 索引 |
| **本地 GPU Cross-Encoder 精排** | — | **`53–107 ms`**（并发重叠于 Pool 3） | 限幅 `<=12` 条 × `360` 字符 + 二进制回环协议 |
| **Pool 3（39,999 文档 / 274,088 切片）** | 同步扫描击穿延迟预算 | **`8–339 ms`**，超时 **`350 ms` 硬熔断** | 守护线程并行 + `Event.wait(remaining)` 软超时熔断器 |
| **4-Pool 端到端召回总耗时** | — | **`103–352 ms`**（死守 `<450 ms` SLA） | 本地热池与 GPU 精排完全隐藏在冷归档 I/O 窗口内 |
| **零 LLM 史官法预演简报** | 手工翻查多源日志数分钟 | **`148–345 ms`**（合成 `<20 ms`，`0` Token） | 4 路并行采证 + 确定性张力状态机 |

当检索边界、冷启动词表 I/O、多池配额和知识库防劣化全部下沉为可单测、可量化的确定性数据结构与状态机后，Agent 推理窗口中每一条被召回的记忆，都退回到可按 `0x0A` 换行 Byte 偏移在 5 毫秒内复核原文的硬证据。
