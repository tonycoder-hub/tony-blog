import { Feed } from 'feed'
import MarkdownIt from 'markdown-it'
import { siteConfig } from '@/config'
import { getPublishedPosts } from '@/utils/content'

const SITE_URL = `${siteConfig.url}/`
const md = new MarkdownIt({ html: false, linkify: true, typographer: true })
const defaultImage = md.renderer.rules.image
const defaultLink = md.renderer.rules.link_open

md.renderer.rules.image = (tokens, idx, opts, env, self) => {
  const src = tokens[idx].attrGet('src')
  if (src && !/^(?:https?:|data:)/i.test(src)) tokens[idx].attrSet('src', new URL(src, SITE_URL).toString())
  return defaultImage ? defaultImage(tokens, idx, opts, env, self) : self.renderToken(tokens, idx, opts)
}

md.renderer.rules.link_open = (tokens, idx, opts, env, self) => {
  const href = tokens[idx].attrGet('href')
  if (href?.startsWith('/')) tokens[idx].attrSet('href', new URL(href, SITE_URL).toString())
  return defaultLink ? defaultLink(tokens, idx, opts, env, self) : self.renderToken(tokens, idx, opts)
}

export async function buildSiteFeed(): Promise<Feed> {
  const posts = (await getPublishedPosts()).slice(0, 30)
  const feed = new Feed({
    title: siteConfig.title,
    description: siteConfig.description,
    id: SITE_URL,
    link: SITE_URL,
    language: siteConfig.lang,
    copyright: `Copyright © ${siteConfig.startYear}–${new Date().getFullYear()} ${siteConfig.author}`,
    updated: posts[0]?.updated ?? posts[0]?.published ?? new Date(),
    generator: "Tony's Notes (Astro + Feed)",
    feedLinks: { rss: new URL('/rss.xml', SITE_URL).toString(), atom: new URL('/atom.xml', SITE_URL).toString() },
    author: { name: siteConfig.author, link: SITE_URL },
  })

  for (const post of posts) {
    const link = new URL(post.url, SITE_URL).toString()
    const isCompiled = post.source === 'ai-compiled'
    const tags = isCompiled ? ['工程实录', ...post.tags.filter(t => t !== '工程实录')] : post.tags
    feed.addItem({
      title: isCompiled ? `[工程实录] ${post.titlePlain}` : post.titlePlain,
      id: link,
      link,
      description: post.description,
      content: post.entry.body ? md.render(post.entry.body.replace(/<!--[\s\S]*?-->/g, '')) : '',
      author: [{ name: siteConfig.author, link: SITE_URL }],
      published: post.published,
      date: post.updated ?? post.published,
      category: tags.map(name => ({ name })),
    })
  }
  return feed
}

async function renderFeed(kind: 'rss' | 'atom'): Promise<Response> {
  const feed = await buildSiteFeed()
  const raw = kind === 'rss' ? feed.rss2() : feed.atom1()
  const xml = raw.replace(
    '<?xml version="1.0" encoding="utf-8"?>',
    '<?xml version="1.0" encoding="utf-8"?>\n<?xml-stylesheet href="/feeds/feed-style.xsl" type="text/xsl"?>',
  )
  return new Response(xml, { headers: { 'Content-Type': `application/${kind}+xml; charset=utf-8` } })
}

export const renderRSSResponse = () => renderFeed('rss')
export const renderAtomResponse = () => renderFeed('atom')
