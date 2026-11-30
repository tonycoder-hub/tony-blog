export interface SeriesDefinition {
  index: string
  id: string
  title: string
  subtitle: string
  aliases: readonly string[]
}

export const FEATURED_SERIES: readonly SeriesDefinition[] = [
  {
    index: '01',
    id: '个人 Agent 系统工程',
    title: '个人 Agent 系统工程',
    subtitle: '控制面、调度面、数据面与多机安全护栏',
    aliases: ['个人 Agent 系统工程', 'agent-systems', 'Agent系统', 'Agent 架构'],
  },
  {
    index: '02',
    id: 'AI 时代的方法与验证',
    title: 'AI 时代的方法与验证',
    subtitle: 'Bias、Diversity、Token 飞轮与端到端验证',
    aliases: ['AI 时代的方法与验证', 'ai-methods', 'AI方法', '方法与验证'],
  },
  {
    index: '03',
    id: '芯片、网络与底层穿透',
    title: '芯片、网络与底层穿透',
    subtitle: '从应用体验向下触达架构、网络与物理直觉',
    aliases: ['芯片、网络与底层穿透', 'systems-penetration', '底层穿透', '系统与底层'],
  },
] as const

export function normalizeSeriesId(raw?: string): string | undefined {
  if (!raw)
    return undefined
  const trimmed = raw.trim()
  if (!trimmed)
    return undefined
  const matched = FEATURED_SERIES.find(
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
    { label: '关于', href: '/about/' },
    { label: '原则', href: '/principles/' },
    { label: '此刻', href: '/now/' },
  ],
} as const
