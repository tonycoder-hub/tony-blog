import { Feed } from 'feed'
import MarkdownIt from 'markdown-it'
import { parse } from 'node-html-parser'
import sanitizeHtml from 'sanitize-html'
import { siteConfig } from '@/config'
import { getPublishedPosts } from '@/utils/content'

const markdownParser = new MarkdownIt({
  html: true,
  linkify: true,
  typographer: true,
})

function absolutizeAssetUrls(htmlContent: string, siteUrl: string): string {
  const doc = parse(htmlContent)

  for (const img of doc.getElementsByTagName('img')) {
    const src = img.getAttribute('src')
    if (src && !/^https?:\/\//i.test(src) && !src.startsWith('data:')) {
      img.setAttribute('src', new URL(src, siteUrl).toString())
    }
  }

  for (const link of doc.getElementsByTagName('a')) {
    const href = link.getAttribute('href')
    if (href && href.startsWith('/')) {
      link.setAttribute('href', new URL(href, siteUrl).toString())
    }
  }

  return doc.toString()
}

export async function buildSiteFeed(): Promise<Feed> {
  const siteUrl = `${siteConfig.url}/`
  const posts = (await getPublishedPosts()).slice(0, 30)

  const feed = new Feed({
    title: siteConfig.title,
    description: siteConfig.description,
    id: siteUrl,
    link: siteUrl,
    language: siteConfig.lang,
    copyright: `Copyright © ${siteConfig.startYear}–${new Date().getFullYear()} ${siteConfig.author}`,
    updated: posts[0]?.updated ?? posts[0]?.published ?? new Date(),
    generator: "Tony's Notes (Astro + Feed)",
    feedLinks: {
      rss: new URL('/rss.xml', siteUrl).toString(),
      atom: new URL('/atom.xml', siteUrl).toString(),
    },
    author: {
      name: siteConfig.author,
      link: siteUrl,
    },
  })

  for (const post of posts) {
    const link = new URL(post.url, siteUrl).toString()
    const rawHtml = post.entry.body
      ? markdownParser.render(post.entry.body.replace(/<!--[\s\S]*?-->/g, ''))
      : ''

    const sanitizedContent = sanitizeHtml(absolutizeAssetUrls(rawHtml, siteUrl), {
      allowedTags: sanitizeHtml.defaults.allowedTags.concat(['img', 'figure', 'figcaption', 'del']),
      allowedAttributes: {
        ...sanitizeHtml.defaults.allowedAttributes,
        img: ['src', 'alt', 'title', 'width', 'height'],
      },
    })

    const isCompiled = post.source === 'ai-compiled'
    const itemTitle = isCompiled ? `[工程实录] ${post.titlePlain}` : post.titlePlain
    const categories = isCompiled
      ? [{ name: '工程实录' }, ...post.tags.filter(t => t !== '工程实录').map(name => ({ name }))]
      : post.tags.map(name => ({ name }))

    feed.addItem({
      title: itemTitle,
      id: link,
      link,
      description: post.description,
      content: sanitizedContent,
      author: [{ name: siteConfig.author, link: siteUrl }],
      published: post.published,
      date: post.updated ?? post.published,
      category: categories,
    })
  }

  return feed
}

export async function renderRSSResponse(): Promise<Response> {
  const feed = await buildSiteFeed()
  const rssXml = feed
    .rss2()
    .replace(
      '<?xml version="1.0" encoding="utf-8"?>',
      '<?xml version="1.0" encoding="utf-8"?>\n<?xml-stylesheet href="/feeds/rss-style.xsl" type="text/xsl"?>',
    )

  return new Response(rssXml, {
    headers: {
      'Content-Type': 'application/rss+xml; charset=utf-8',
    },
  })
}

export async function renderAtomResponse(): Promise<Response> {
  const feed = await buildSiteFeed()
  const atomXml = feed
    .atom1()
    .replace(
      '<?xml version="1.0" encoding="utf-8"?>',
      '<?xml version="1.0" encoding="utf-8"?>\n<?xml-stylesheet href="/feeds/atom-style.xsl" type="text/xsl"?>',
    )

  return new Response(atomXml, {
    headers: {
      'Content-Type': 'application/atom+xml; charset=utf-8',
    },
  })
}
