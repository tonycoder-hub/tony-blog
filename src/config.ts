export interface SeriesDefinition {
  index: string
  id: string
  title: string
  subtitle: string
  aliases: readonly string[]
}

export const ORIGINAL_SERIES: readonly SeriesDefinition[] = [
  {
    index: '01',
    id: 'AI 时代的方法与验证',
    title: 'AI 时代的方法与验证',
    subtitle: 'Bias、Diversity、Token 飞轮与工具复利',
    aliases: ['AI 时代的方法与验证', 'ai-methods', 'AI方法', '方法与验证'],
  },
  {
    index: '02',
    id: '芯片、网络与底层穿透',
    title: '芯片、网络与底层穿透',
    subtitle: '从应用体验向下触达架构、芯片与物理直觉',
    aliases: ['芯片、网络与底层穿透', 'systems-penetration', '底层穿透', '系统与底层'],
  },
  {
    index: '03',
    id: '随笔与思考',
    title: '随笔与思考',
    subtitle: '写作、自我觉察、消费体验与长期主义',
    aliases: ['随笔与思考', 'essays', '随笔', '思考'],
  },
] as const

export const ENGINEERING_SERIES: readonly SeriesDefinition[] = [
  {
    index: '01',
    id: '个人 Agent 系统工程',
    title: '个人 Agent 系统工程',
    subtitle: '控制面、记忆分池、假绿自愈与工作站防膨胀',
    aliases: ['个人 Agent 系统工程', 'agent-systems', 'Agent系统', 'Agent 架构'],
  },
  {
    index: '02',
    id: 'AI 时代的方法与验证',
    title: 'AI 时代的方法与验证',
    subtitle: '规范驱动 Review、开源熔断与反压缩实验台',
    aliases: ['AI 时代的方法与验证', 'ai-methods', 'AI方法', '方法与验证'],
  },
] as const

export const ALL_SERIES: readonly SeriesDefinition[] = [
  ENGINEERING_SERIES[0],
  ...ORIGINAL_SERIES,
] as const

export const FEATURED_SERIES: readonly SeriesDefinition[] = ORIGINAL_SERIES

export function normalizeSeriesId(raw?: string): string | undefined {
  if (!raw)
    return undefined
  const trimmed = raw.trim()
  if (!trimmed)
    return undefined
  const matched = ALL_SERIES.find(
    s => s.id === trimmed || s.title === trimmed || s.aliases.includes(trimmed),
  )
  return matched ? matched.id : trimmed
}

export const siteConfig = {
  title: "Tony's Notes",
  tagline: '系统、模型与工程底稿',
  description:
    'Tony 的个人技术与思考底稿——关于个人 Agent 系统工程、AI 时代的方法与验证，以及芯片、网络与底层穿透。',
  author: 'Tony',
  url: 'https://blog.tonyaeth.top',
  lang: 'zh-CN',
  startYear: 2026,
  favicon: '/icons/favicon.svg',
  heroLead:
    '一名对系统、网络、模型与 AI 工程落地着迷的工程师。这里记录日常推演、结构拆解与持续迭代中的思考底稿。',
  epigraph: {
    lines: [
      'To give away yourself keeps yourself still,',
      'And you must live, drawn by your own sweet skill.',
    ],
    attribution: 'William Shakespeare, Sonnet 16',
  },
  nav: [
    { label: '文章', href: '/' },
    { label: '工程实录', href: '/engineering/' },
    { label: '关于', href: '/about/' },
    { label: '原则', href: '/principles/' },
    { label: '此刻', href: '/now/' },
  ],
} as const
