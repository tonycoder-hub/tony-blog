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
  diagramCount: number
  diagramBadge: string
  readingMinutes: number
}

export interface MonthGroup {
  month: number
  monthLabel: string
  posts: EnrichedPost[]
}

export interface YearGroup {
  year: number
  months: MonthGroup[]
  totalCount: number
}

export function getPostSlug(post: PostEntry): string {
  return post.id.replace(/\.(md|mdx)$/i, '')
}

export function formatDateISO(date: Date): string {
  const y = date.getUTCFullYear()
  const m = String(date.getUTCMonth() + 1).padStart(2, '0')
  const d = String(date.getUTCDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export function formatDateMonthDay(date: Date): string {
  const m = String(date.getUTCMonth() + 1).padStart(2, '0')
  const d = String(date.getUTCDate()).padStart(2, '0')
  return `${m}.${d}`
}

export function estimateReadingMinutes(body = ''): number {
  const clean = body
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]+\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/[#>*_`~|-]/g, ' ')
  const cjkChars = (clean.match(/[\u4E00-\u9FFF\u3400-\u4DBF\u3040-\u30FF\uAC00-\uD7AF]/g) || []).length
  const latinWords = clean
    .replace(/[\u4E00-\u9FFF\u3400-\u4DBF\u3040-\u30FF\uAC00-\uD7AF]/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .length
  return Math.max(1, Math.round(cjkChars / 350 + latinWords / 220))
}

export function countPostDiagrams(body = ''): number {
  const withoutCode = body.replace(/```[\s\S]*?```/g, '').replace(/~~~[\s\S]*?~~~/g, '')
  const mdMatches = [...withoutCode.matchAll(/!\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g)]
  const htmlMatches = [...withoutCode.matchAll(/<img\b[^>]*\bsrc=["']([^"']+)["'][^>]*>/gi)]

  let count = 0
  for (const match of [...mdMatches, ...htmlMatches]) {
    const src = (match[1] || '').split('?')[0].split('#')[0].toLowerCase()
    if (src.endsWith('.svg') || src.includes('/diagrams/')) {
      count += 1
    }
  }
  return count
}

export function formatDiagramBadge(count: number): string {
  if (count <= 0)
    return ''
  if (count === 1)
    return '含图解'
  return `含 ${count} 张图解`
}

export function extractFallbackDescription(body = ''): string {
  const lines = body
    .replace(/```[\s\S]*?```/g, '')
    .split('\n')

  for (const line of lines) {
    const trimmed = line.trim()
    if (!trimmed)
      continue
    if (/^(?:#|>|!\[|[-*+]\s|\d+\.\s|\||---|===|:::)/.test(trimmed))
      continue

    const plain = trimmed
      .replace(/!\[([^\]]*)\]\([^)]+\)/g, '')
      .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
      .replace(/`([^`]+)`/g, '$1')
      .replace(/~~([^~]+)~~/g, '$1')
      .replace(/[*_~]/g, '')
      .replace(/\s+/g, ' ')
      .trim()

    if (plain.length > 0) {
      return plain.length > 130 ? `${plain.slice(0, 128)}…` : plain
    }
  }
  return ''
}

export function enrichPost(entry: PostEntry): EnrichedPost {
  const slug = getPostSlug(entry)
  const published = entry.data.published
  const diagramCount = countPostDiagrams(entry.body)
  const series = normalizeSeriesId(entry.data.series)

  return {
    entry,
    slug,
    url: `/posts/${slug}/`,
    titleRaw: entry.data.title,
    titleHtml: formatTitleHtml(entry.data.title),
    titlePlain: stripTitleMarkup(entry.data.title),
    description: entry.data.description?.trim() || extractFallbackDescription(entry.body),
    published,
    updated: entry.data.updated,
    year: published.getUTCFullYear(),
    month: published.getUTCMonth() + 1,
    dateISO: formatDateISO(published),
    dateMonthDay: formatDateMonthDay(published),
    tags: entry.data.tags ?? [],
    series,
    featured: Boolean(entry.data.featured),
    lang: entry.data.lang || 'zh',
    source: entry.data.source ?? 'original',
    diagramCount,
    diagramBadge: formatDiagramBadge(diagramCount),
    readingMinutes: estimateReadingMinutes(entry.body),
  }
}

export async function getPublishedPosts(): Promise<EnrichedPost[]> {
  const rawPosts = await getCollection('posts', ({ data }) => !data.draft)
  return rawPosts
    .map(enrichPost)
    .sort((a, b) => b.published.getTime() - a.published.getTime())
}

export async function getOriginalPosts(): Promise<EnrichedPost[]> {
  const posts = await getPublishedPosts()
  return posts.filter(post => post.source === 'original')
}

export async function getCompiledPosts(): Promise<EnrichedPost[]> {
  const posts = await getPublishedPosts()
  return posts.filter(post => post.source === 'ai-compiled')
}

export function groupPostsByYearAndMonth(posts: EnrichedPost[]): YearGroup[] {
  const yearMap = new Map<number, Map<number, EnrichedPost[]>>()

  for (const post of posts) {
    let monthMap = yearMap.get(post.year)
    if (!monthMap) {
      monthMap = new Map()
      yearMap.set(post.year, monthMap)
    }
    const list = monthMap.get(post.month) ?? []
    list.push(post)
    monthMap.set(post.month, list)
  }

  return [...yearMap.entries()]
    .sort(([a], [b]) => b - a)
    .map(([year, monthMap]) => {
      const months: MonthGroup[] = [...monthMap.entries()]
        .sort(([a], [b]) => b - a)
        .map(([month, monthPosts]) => ({
          month,
          monthLabel: `${String(month).padStart(2, '0')} 月`,
          posts: monthPosts,
        }))

      return {
        year,
        months,
        totalCount: months.reduce((sum, m) => sum + m.posts.length, 0),
      }
    })
}

export function getSeriesStats(
  posts: EnrichedPost[],
  seriesList: readonly SeriesDefinition[] = ORIGINAL_SERIES,
) {
  return seriesList.map(series => ({
    ...series,
    count: posts.filter(p => p.series === series.id).length,
  }))
}

export function getCompiledSeriesFilters(posts: EnrichedPost[]): Array<{ id: string, title: string, count: number }> {
  const counts = new Map<string, number>()
  for (const post of posts) {
    if (post.series) {
      counts.set(post.series, (counts.get(post.series) ?? 0) + 1)
    }
  }

  const preferredOrder = [
    ...ENGINEERING_SERIES.map(s => s.id),
    ...ALL_SERIES.map(s => s.id),
  ]
  const seen = new Set<string>()
  const ordered: Array<{ id: string, title: string, count: number }> = []

  for (const id of preferredOrder) {
    if (seen.has(id))
      continue
    const count = counts.get(id) ?? 0
    if (count > 0) {
      seen.add(id)
      ordered.push({ id, title: id, count })
    }
  }

  for (const [id, count] of counts.entries()) {
    if (!seen.has(id) && count > 0) {
      seen.add(id)
      ordered.push({ id, title: id, count })
    }
  }

  return ordered
}

export function getAllTags(posts: EnrichedPost[]): Array<{ tag: string, count: number }> {
  const counts = new Map<string, number>()
  for (const post of posts) {
    for (const tag of post.tags) {
      counts.set(tag, (counts.get(tag) ?? 0) + 1)
    }
  }
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-CN'))
    .map(([tag, count]) => ({ tag, count }))
}
