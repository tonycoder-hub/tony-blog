# Tony's Notes (`blog.tonyaeth.top`)

[![Build and Deploy Blog](https://github.com/tonycoder-hub/tony-blog/actions/workflows/deploy.yml/badge.svg)](https://github.com/tonycoder-hub/tony-blog/actions/workflows/deploy.yml)

基于 [Astro](https://astro.build) 与开源出版物主题 [`radishzzz/astro-theme-retypeset`](https://github.com/radishzzz/astro-theme-retypeset)（MIT）深度精调的静态技术博客与开源实验仓集合。

## 开源工具与零依赖实验仓（MIT · 54 项离线单测全接入 CI）

本仓库内置 6 个纯 Python 标准库（零第三方依赖）的可复现工程实验仓与交互工具，对应「AI 推理与 Agent 工程」7 篇实测文章：

| # | 目录 | 主题与核心能力 | 线上文章 / 工具 | 单测 |
|---:|---|---|---|---:|
| 01 | [`tools/tco-model/`](./tools/tco-model) | 2027 GPU 自建 vs API 盈亏平衡数学引擎 + 零 CDN 交互计算器 | [文章](https://blog.tonyaeth.top/posts/2026-12-23-gpu-vs-api-tco-breakeven-2027/) · [在线计算器](https://blog.tonyaeth.top/tools/gpu-vs-api-tco.html) | `17` |
| 02 | [`labs/cancel-propagation-lab/`](./labs/cancel-propagation-lab) | 四层真实 TCP/HTTP SSE 断连与取消传播压测（S1–S6） | [文章](https://blog.tonyaeth.top/posts/2026-12-23-llm-timeout-cancel-propagation-lab/) | `10` |
| 03 | [`labs/blind-vote-lab/`](./labs/blind-vote-lab) | 异构三家族盲审共因失效实验（30 题 Decimal 规则引擎 × 4 组阶梯对照） | [文章](https://blog.tonyaeth.top/posts/2026-12-26-three-models-agreed-still-wrong-lab/) | `7` |
| 04 | [`labs/agent-idempotency-lab/`](./labs/agent-idempotency-lab) | Agent 写工具 3×3 故障注入（真实 TCP RST + SQLite WAL + OS `SIGKILL`） | [文章](https://blog.tonyaeth.top/posts/2026-12-25-agent-pull-the-plug-idempotency-lab/) | `7` |
| 05 | [`labs/llm-gate-lab/`](./labs/llm-gate-lab) | LLM 模型换版最小回归门禁（40 题 × 3 轮、合成金丝雀与四档 CI 退出码） | [文章](https://blog.tonyaeth.top/posts/2026-12-26-llm-upgrade-regression-gate-lab/) | `9` |
| 06 | [`labs/acceptance-lab/`](./labs/acceptance-lab) | 共享环境的 15 种读写顺序与 27 种交付组合 | [版本误采](https://blog.tonyaeth.top/posts/2026-12-28-shared-slot-aba/) · [交付回读](https://blog.tonyaeth.top/posts/2026-12-28-reopen-deliverables/) | `4` |

## 目录结构

```text
tony-blog-site/
├── .github/workflows/deploy.yml       # GitHub Actions CI（含 58 项单测、洁净室与 OG 门禁）与静态部署
├── labs/                              # 5 个零依赖 Python 标准库工程实测实验仓（MIT）
├── tools/tco-model/                   # GPU vs API TCO 数学模型与单测（MIT）
├── scripts/
│   ├── cleanroom_check.py             # 洁净室、OG 卡片尺寸（1200×630）、dist HTML 与站内断链校验
│   └── verify_all.py                  # 全量 58 项隔离单测 + 洁净室总入口（已接入 pnpm build）
├── public/
│   ├── diagrams/*.svg                 # 矢量架构与实测图表
│   ├── og/*.png                       # 1200×630 OpenGraph / Twitter 大图分享卡片
│   ├── tools/gpu-vs-api-tco.html      # 零 CDN 单页交互式 TCO 计算器
│   ├── feeds/                         # RSS / Atom XSLT 样式表
│   ├── fonts/EarlySummer-VF-Split     # Unicode-range 按需分片中文衬线字族
│   └── icons/favicon.svg              # 站点头标
├── src/
│   ├── config.ts                      # 站点元信息、Hero 题记、精选专题与作品列表
│   ├── content.config.ts              # Astro Content Collections 强类型 Schema
│   ├── content/{posts,pages}/         # 长文正文与 about / principles / now 页面
│   ├── layouts/                       # Head（零闪烁主题 + OG 大图）& Layout
│   ├── components/                    # TopBar、Footer、SearchModal(Pagefind)、Lightbox、TOC
│   └── pages/                         # 首页、文章页、工程实录、作品页、RSS/Atom
└── LICENSE                            # MIT License
```

## 本地开发、测试与门禁校验

```bash
# 1. 前端构建（自动串联 58 项隔离单测 + 洁净室 + astro check + astro build + dist OG 校验 + Pagefind）
pnpm install
pnpm dev       # 本地开发预览
pnpm verify    # 单独运行 58 项 Python 单测 + 洁净室/OG/断链门禁
pnpm build     # 完整 CI 门禁 + 静态构建与全文索引
pnpm preview   # 预览 dist/（含 Pagefind ⌘K 全文检索）
```

## Frontmatter 契约（`src/content/posts/*.md`）

```yaml
---
title: "文章标题（支持 ~~删除词~~）"
published: 2026-12-26
updated: 2026-12-28 # 可选
description: "摘要，用于首页列表、文章导语及 SEO/RSS"
tags: ["Agent工程", "CI门禁"]
series: "AI 时代的方法与验证" # 可选：匹配首页精选专题带
featured: true # 可选
draft: false # 可选
lang: zh # 可选
source: "original" # original | ai-compiled
ogImage: "/og/llm-gate-lab.png" # 可选：1200×630 分享大图（默认 /og/default.png）
---
```

- 标题中的 `~~删除词~~` 在正文 `<h1>` 与列表中渲染为 `<del>`，在 `<title>`、`og:title`、RSS `<title>` 与 Pagefind 检索标题中自动剥离 `~~`。
- 正文中使用 `![图注](/diagrams/xxx.svg)` 自动渲染为宽幅破栏 `<figure class="diagram-figure">` 并支持全屏 `<dialog>` 1x–4x 矢量无损缩放。

## 致谢与许可

本项目保留并遵守 [`radishzzz/astro-theme-retypeset`](https://github.com/radishzzz/astro-theme-retypeset) 的 [MIT License](./LICENSE)。
