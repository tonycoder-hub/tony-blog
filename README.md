# Tony's Notes (`blog.tonyaeth.top`)

基于 [Astro](https://astro.build) 与开源出版物主题 [`radishzzz/astro-theme-retypeset`](https://github.com/radishzzz/astro-theme-retypeset)（MIT）深度精调的静态技术博客工程。

## 目录结构

```text
tony-blog-site/
├── .github/workflows/deploy.yml   # GitHub Actions 自动构建与可选 SSH rsync 部署
├── public/
│   ├── diagrams/*.svg             # 矢量架构与原理图解（原生不改动）
│   ├── feeds/                     # RSS / Atom XSLT 样式表
│   ├── fonts/EarlySummer-VF-Split # Unicode-range 按需分片中文衬线字族
│   └── icons/favicon.svg          # 站点头标
├── src/
│   ├── config.ts                  # 站点元信息、Hero 题记、精选专题配置
│   ├── content.config.ts          # Astro Content Collections 强类型 Schema
│   ├── content/
│   │   ├── posts/*.md             # 长文正文（兼容 ~~删除线~~ 标题与 /diagrams/*.svg）
│   │   └── pages/                 # about.md / principles.md / now.md
│   ├── layouts/                   # Head（零闪烁主题脚本）& Layout（阅读进度条 + 全局控件）
│   ├── components/                # TopBar、Footer、SearchModal(Pagefind)、DiagramLightbox、TOC
│   ├── pages/                     # 首页、文章页、关于/原则/此刻、rss.xml/feed.xml/atom.xml
│   ├── plugins/                   # Remark/Rehype 插件（图解破栏、代码块栏、阅读时长等）
│   ├── styles/                    # Archival Paper & Espresso Ink 设计令牌与排印样式
│   └── utils/                     # 标题 ~~ 剥离/渲染、内容索引与图解计数、Feed 生成
└── LICENSE                        # 保留上游 astro-theme-retypeset MIT 许可
```

## 本地开发与构建

```bash
pnpm install
pnpm dev       # 本地开发预览
pnpm build     # astro check + astro build + pagefind 静态索引构建
pnpm preview   # 预览 dist/（含 Pagefind ⌘K 全文检索）
```

## Frontmatter 契约（`src/content/posts/*.md`）

```yaml
---
title: "文章标题（支持 ~~删除词~~）"
published: 2026-12-01
updated: 2026-12-02 # 可选
description: "摘要，用于首页列表、文章导语及 SEO/RSS"
tags: [Agent架构, 分布式系统]
series: 个人 Agent 系统工程 # 可选：匹配首页精选专题带
featured: true # 可选
draft: false # 可选
lang: zh # 可选
---
```

- 标题中的 `~~删除词~~` 在正文 `<h1>` 与列表中渲染为精致 `<del>`，在 `<title>`、`og:title`、RSS `<title>` 与 Pagefind 检索标题中自动剥离 `~~`。
- 正文中使用 `![图注](/diagrams/xxx.svg)` 自动渲染为宽幅破栏 `<figure class="diagram-figure">` 并支持全屏 `<dialog>` 1x–4x 矢量无损缩放。

## 致谢与许可

本项目保留并遵守 [`radishzzz/astro-theme-retypeset`](https://github.com/radishzzz/astro-theme-retypeset) 的 [MIT License](./LICENSE)。
