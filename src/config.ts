export interface SeriesDefinition {
  index: string
  id: string
  title: string
  subtitle: string
  aliases: readonly string[]
}

export const ORIGINAL_SERIES: readonly SeriesDefinition[] = [
  { index: '01', id: 'AI 时代的方法与验证', title: 'AI 时代的方法与验证', subtitle: 'Bias、Diversity、Token 飞轮与工具复利', aliases: ['AI 时代的方法与验证', 'ai-methods', 'AI方法', '方法与验证'] },
  { index: '02', id: '芯片、网络与底层穿透', title: '芯片、网络与底层穿透', subtitle: '从应用体验向下触达架构、芯片与物理直觉', aliases: ['芯片、网络与底层穿透', 'systems-penetration', '底层穿透', '系统与底层'] },
  { index: '03', id: '随笔与思考', title: '随笔与思考', subtitle: '写作、自我觉察、消费体验与长期主义', aliases: ['随笔与思考', 'essays', '随笔', '思考'] },
] as const

export const ENGINEERING_SERIES: readonly SeriesDefinition[] = [
  { index: '01', id: '个人 Agent 系统工程', title: '个人 Agent 系统工程', subtitle: '控制面、记忆分池、假绿自愈与工作站防膨胀', aliases: ['个人 Agent 系统工程', 'agent-systems', 'Agent系统', 'Agent 架构'] },
  { index: '02', id: 'AI 时代的方法与验证', title: 'AI 时代的方法与验证', subtitle: '规范驱动 Review、开源熔断与反压缩实验台', aliases: ['AI 时代的方法与验证', 'ai-methods', 'AI方法', '方法与验证'] },
] as const

export const ALL_SERIES: readonly SeriesDefinition[] = [ENGINEERING_SERIES[0], ...ORIGINAL_SERIES] as const
export const FEATURED_SERIES: readonly SeriesDefinition[] = ORIGINAL_SERIES

export function normalizeSeriesId(raw?: string): string | undefined {
  const trimmed = raw?.trim()
  if (!trimmed) return undefined
  return ALL_SERIES.find(s => s.id === trimmed || s.title === trimmed || s.aliases.includes(trimmed))?.id ?? trimmed
}

export interface ProjectItem {
  index: string; name: string; repo: string; url: string; language: string; status: string
  summary: string; highlight: string; tags: readonly string[]
}

export const PROJECTS: readonly ProjectItem[] = [
  {
    index: '01', name: 'helm-dualsense', repo: 'tonycoder-hub/helm-dualsense', url: 'https://github.com/tonycoder-hub/helm-dualsense',
    language: 'Swift', status: '开源',
    summary: '把 PS5 DualSense 手柄改造成可配置的 macOS 指针、滚轮与按住说话语音控制器。',
    highlight: '嫌鼠标宏和麦克风切换太烦顺手倒腾出来的原生 Swift 小工具，贴合语音口述驱动工作流。',
    tags: ['macOS', 'DualSense', '语音工作流'],
  },
  {
    index: '02', name: 'ptctl', repo: 'tonycoder-hub/ptctl', url: 'https://github.com/tonycoder-hub/ptctl',
    language: 'Go', status: 'v0.4.0-alpha.1',
    summary: '保守、以内容可验证为核心的私有 BitTorrent Tracker 命令行工具（pt / ptctl）。',
    highlight: '把站点、下载器与文件系统视作三个独立信任域，默认全只读零写入对账，写操作显式隔离确认——非常典型的边界隔离工程品味。',
    tags: ['CLI', '信任域隔离', '只读对账'],
  },
  {
    index: '03', name: 'tony-blog', repo: 'tonycoder-hub/tony-blog', url: 'https://github.com/tonycoder-hub/tony-blog',
    language: 'Astro / TypeScript', status: '本站工程',
    summary: '你正在看的这座小站（blog.tonyaeth.top），基于 MIT 主题 astro-theme-retypeset 深度精调。',
    highlight: '暖棉纸/深炭墨出版物色板、1040px 宽幅矢量 SVG 展陈与暗黑暖纸画板、本人原创与 AI 源码实录双轨分离、Pagefind ⌘K 全文检索与 GitHub Actions 自动部署。',
    tags: ['Editorial UI', 'SVG 展陈', 'Pagefind'],
  },
  {
    index: '04', name: 'gpu-vs-api-tco', repo: 'blog.tonyaeth.top/tools/gpu-vs-api-tco', url: 'https://blog.tonyaeth.top/tools/gpu-vs-api-tco.html',
    language: 'HTML / Python', status: '在线工具 · MIT',
    summary: '2027 自建 GPU vs API 推理成本盈亏平衡交互式计算器与纯 Python 数学建模引擎。',
    highlight: '零 CDN 单页实时绘制对数坐标盈亏曲线，把昼夜峰谷比、N+1 高可用、64k KV-Cache 吞吐衰减、Prefix Cache 剪刀差与运维人头一次算透，附 17 项确定性单测。',
    tags: ['推理基础设施', 'TCO建模', '交互工具'],
  },
  {
    index: '05', name: 'cancel-propagation-lab', repo: 'tonycoder-hub/tony-blog/labs/cancel-propagation-lab', url: 'https://github.com/tonycoder-hub/tony-blog/tree/main/labs/cancel-propagation-lab',
    language: 'Python (stdlib)', status: '实验仓 · MIT',
    summary: '零依赖三跳真实环回 TCP/HTTP SSE 断连实验仓，量化 LLM 请求超时后的孤儿 Token 燃烧与 KV 槽位放大。',
    highlight: '无内存共享标志位、纯靠内核 TCP FIN/RST 逐跳传递取消信号，30 轮实测对比 S1–S6 六种线上网关架构，一键输出 CSV、JSON 与 960×540 SVG 图表。',
    tags: ['取消传播', '高并发网关', '压测实验'],
  },
  {
    index: '06', name: 'agent-idempotency-lab', repo: 'tonycoder-hub/tony-blog/labs/agent-idempotency-lab', url: 'https://github.com/tonycoder-hub/tony-blog/tree/main/labs/agent-idempotency-lab',
    language: 'Python (stdlib)', status: '实验仓 · MIT',
    summary: '面向生产写工具 Agent 的 3×3 故障注入实验仓：真实 TCP RST、SQLite WAL 账本与 OS SIGKILL 进程强杀。',
    highlight: '180 轮实测证伪「重试现造 uuid4()」伪幂等，验证写前意图 WAL + 确定性业务幂等键 + 恢复对账 + HTTP 409 载荷防冲突的 100% 精确一次闭环。',
    tags: ['Agent工程', '幂等性', '故障注入'],
  },
  {
    index: '07', name: 'blind-vote-lab', repo: 'tonycoder-hub/tony-blog/labs/blind-vote-lab', url: 'https://github.com/tonycoder-hub/tony-blog/tree/main/labs/blind-vote-lab',
    language: 'Python (stdlib)', status: '实验仓 · MIT',
    summary: '异构三家族盲审共因失效实验仓：确定性采购对账规则引擎 + 4 组阶梯对照实测（360 次真实跨家族盲审）。',
    highlight: '实测对照「保留原件 / 误导摘要 / 显式缺失清单 / 静默丢字段」四种上游形态：前三种下三票同错均为 0%，静默上游失真则触发两强模型 φ=+1.00 锁步与 30.0% 多数票错判。',
    tags: ['多模型盲审', '共因失效', '评估实验'],
  },
  {
    index: '08', name: 'llm-gate-lab', repo: 'tonycoder-hub/tony-blog/labs/llm-gate-lab', url: 'https://github.com/tonycoder-hub/tony-blog/tree/main/labs/llm-gate-lab',
    language: 'Python (stdlib)', status: '实验仓 · MIT',
    summary: 'LLM 模型换版最小回归门禁：40 条确定性工具调用用例 × 3 轮采样、合成金丝雀自检与四档 CI 退出码（GO / HOLD / VETO / ERROR）。',
    highlight: '480 次逻辑请求对照「同级升级」与「跨模型替换」，实测越权零容忍拦截、逐题迁移矩阵与尾延迟 p95 回归诊断。',
    tags: ['CI门禁', 'Agent安全', '回归测试'],
  },
] as const

export interface FriendLink { name: string; url: string; domain: string; description: string }

export const FRIENDS: readonly FriendLink[] = [
  {
    name: "riba2534's Blog", url: 'https://blog.riba2534.cn/', domain: 'blog.riba2534.cn',
    description: '凡事有交代，件件有着落，事事有回音 · Agent 工作台架构调研、逆向实测与实用开源',
  },
] as const

export interface CommentsConfig {
  giscusInstalled: boolean; repo: string; repoId: string; category: string; categoryId: string; discussionsUrl: string
}

export const siteConfig = {
  title: "Tony's Notes",
  tagline: '系统、模型与工程底稿',
  description: 'Tony 的个人技术与思考底稿——关于个人 Agent 系统工程、AI 时代的方法与验证，以及芯片、网络与底层穿透。',
  author: 'Tony',
  url: 'https://blog.tonyaeth.top',
  lang: 'zh-CN',
  startYear: 2026,
  favicon: '/icons/favicon.svg',
  heroLead: '一名对系统、网络、模型与 AI 工程落地着迷的工程师。这里记录日常推演、结构拆解与持续迭代中的思考底稿。',
  epigraph: {
    lines: ['To give away yourself keeps yourself still,', 'And you must live, drawn by your own sweet skill.'],
    attribution: 'William Shakespeare, Sonnet 16',
  },
  nav: [
    { label: '文章', href: '/' }, { label: '工程实录', href: '/engineering/' }, { label: '作品', href: '/projects/' },
    { label: '关于', href: '/about/' }, { label: '原则', href: '/principles/' }, { label: '此刻', href: '/now/' },
  ],
  comments: {
    giscusInstalled: true,
    repo: 'tonycoder-hub/tony-blog',
    repoId: 'R_kgDOWB97wA',
    category: 'General',
    categoryId: 'DIC_kwDOWB97wM4DMbAU',
    discussionsUrl: 'https://github.com/tonycoder-hub/tony-blog/discussions',
  } as CommentsConfig,
} as const
