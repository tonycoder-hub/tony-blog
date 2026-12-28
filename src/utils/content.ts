import type { CollectionEntry } from 'astro:content'
import type { SeriesDefinition } from '@/config'
import { getCollection } from 'astro:content'
import { ALL_SERIES, ENGINEERING_SERIES, ORIGINAL_SERIES, normalizeSeriesId } from '@/config'
import { formatTitleHtml, stripTitleMarkup } from '@/utils/title'

export type PostEntry = CollectionEntry<'posts'>
export type PostSource = 'original' | 'ai-compiled'

export interface EnrichedPost {
  entry: PostEntry
  slug: string
  url: string
  titleRaw: string
  titleHtml: string
  titlePlain: string
  description: string
  published: Date
  updated?: Date
  year: number
  month: number
  dateISO: string
  dateMonthDay: string
  tags: string[]
  series?: string
  featured: boolean
  lang: string
  source: PostSource
  ogImage?: string
  diagramCount: number
  diagramBadge: string
  readingMinutes: number
}

export interface MonthGroup { month: number, monthLabel: string, posts: EnrichedPost[] }
export interface YearGroup { year: number, months: MonthGroup[], totalCount: number }

const CJK_RE = /[\u4E00-\u9FFF\u3400-\u4DBF\u3040-\u30FF\uAC00-\uD7AF]/g
const pad2 = (n: number) => String(n).padStart(2, '0')
export const getPostSlug = (post: PostEntry) => post.id.replace(/\.(md|mdx)$/i, '')
export const formatDateISO = (d: Date) => `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())}`
export const formatDateMonthDay = (d: Date) => `${pad2(d.getUTCMonth() + 1)}.${pad2(d.getUTCDate())}`

export function estimateReadingMinutes(body = ''): number {
  const clean = body.replace(/```[\s\S]*?```/g, ' ').replace(/!\[[^\]]*\]\([^)]+\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/[#>*_`~|-]/g, ' ')
  const cjk = (clean.match(CJK_RE) || []).length
  const latin = clean.replace(CJK_RE, ' ').trim().split(/\s+/).filter(Boolean).length
  return Math.max(1, Math.round(cjk / 350 + latin / 220))
}

export function countPostDiagrams(body = ''): number {
  const stripped = body.replace(/```[\s\S]*?```/g, '').replace(/~~~[\s\S]*?~~~/g, '')
  const matches = [
    ...stripped.matchAll(/!\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g),
    ...stripped.matchAll(/<img\b[^>]*\bsrc=["']([^"']+)["'][^>]*>/gi),
  ]
  return matches.filter(m => {
    const src = (m[1] || '').split(/[?#]/)[0].toLowerCase()
    return src.endsWith('.svg') || src.includes('/diagrams/')
  }).length
}

export const formatDiagramBadge = (n: number) => (n <= 0 ? '' : n === 1 ? '含图解' : `含 ${n} 张图解`)

export function extractFallbackDescription(body = ''): string {
  for (const raw of body.replace(/```[\s\S]*?```/g, '').split('\n')) {
    const line = raw.trim()
    if (!line || /^(?:#|>|!\[|[-*+]\s|\d+\.\s|\||---|===|:::)/.test(line)) continue
    const plain = line.replace(/!\[([^\]]*)\]\([^)]+\)/g, '').replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
      .replace(/`([^`]+)`/g, '$1').replace(/~~([^~]+)~~/g, '$1').replace(/[*_~]/g, '').replace(/\s+/g, ' ').trim()
    if (plain) return plain.length > 130 ? `${plain.slice(0, 128)}…` : plain
  }
  return ''
}

export function enrichPost(entry: PostEntry): EnrichedPost {
  const slug = getPostSlug(entry)
  const published = entry.data.published
  const diagramCount = countPostDiagrams(entry.body)
  return {
    entry, slug, url: `/posts/${slug}/`,
    titleRaw: entry.data.title, titleHtml: formatTitleHtml(entry.data.title), titlePlain: stripTitleMarkup(entry.data.title),
    description: entry.data.description?.trim() || extractFallbackDescription(entry.body),
    published, updated: entry.data.updated, year: published.getUTCFullYear(), month: published.getUTCMonth() + 1,
    dateISO: formatDateISO(published), dateMonthDay: formatDateMonthDay(published),
    tags: entry.data.tags ?? [], series: normalizeSeriesId(entry.data.series),
    featured: Boolean(entry.data.featured), lang: entry.data.lang || 'zh', source: entry.data.source ?? 'original',
    ogImage: entry.data.ogImage?.trim() || undefined,
    diagramCount, diagramBadge: formatDiagramBadge(diagramCount), readingMinutes: estimateReadingMinutes(entry.body),
  }
}

export async function getPublishedPosts(): Promise<EnrichedPost[]> {
  return (await getCollection('posts', ({ data }) => !data.draft))
    .map(enrichPost)
    .sort((a, b) => b.published.getTime() - a.published.getTime())
}

export const getOriginalPosts = async () => (await getPublishedPosts()).filter(p => p.source === 'original')
export const getCompiledPosts = async () => (await getPublishedPosts()).filter(p => p.source === 'ai-compiled')

export function groupPostsByYearAndMonth(posts: EnrichedPost[]): YearGroup[] {
  const yearMap = new Map<number, Map<number, EnrichedPost[]>>()
  for (const post of posts) {
    let months = yearMap.get(post.year)
    if (!months) { months = new Map(); yearMap.set(post.year, months) }
    const list = months.get(post.month) ?? []
    list.push(post)
    months.set(post.month, list)
  }
  return [...yearMap.entries()].sort(([a], [b]) => b - a).map(([year, monthMap]) => {
    const months: MonthGroup[] = [...monthMap.entries()].sort(([a], [b]) => b - a)
      .map(([month, monthPosts]) => ({ month, monthLabel: `${pad2(month)} 月`, posts: monthPosts }))
    return { year, months, totalCount: months.reduce((s, m) => s + m.posts.length, 0) }
  })
}

export function getSeriesStats(posts: EnrichedPost[], seriesList: readonly SeriesDefinition[] = ORIGINAL_SERIES) {
  return seriesList.map(s => ({ ...s, count: posts.filter(p => p.series === s.id).length }))
}

export function getCompiledSeriesFilters(posts: EnrichedPost[]): Array<{ id: string, title: string, count: number }> {
  const counts = new Map<string, number>()
  for (const p of posts) if (p.series) counts.set(p.series, (counts.get(p.series) ?? 0) + 1)
  const order = [...new Set([...ENGINEERING_SERIES.map(s => s.id), ...ALL_SERIES.map(s => s.id), ...counts.keys()])]
  return order.filter(id => (counts.get(id) ?? 0) > 0).map(id => ({ id, title: id, count: counts.get(id)! }))
}

export function getAllTags(posts: EnrichedPost[]): Array<{ tag: string, count: number }> {
  const counts = new Map<string, number>()
  for (const p of posts) for (const t of p.tags) counts.set(t, (counts.get(t) ?? 0) + 1)
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-CN')).map(([tag, count]) => ({ tag, count }))
}
