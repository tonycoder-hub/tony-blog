import { toString } from 'mdast-util-to-string'

const CJK_RE = /[\u4E00-\u9FFF\u3400-\u4DBF\u3040-\u30FF\uAC00-\uD7AF]/g

export function remarkReadingTime() {
  return (tree, { data }) => {
    const text = toString(tree) || ''
    const cjk = (text.match(CJK_RE) || []).length
    const latin = text.replace(CJK_RE, ' ').trim().split(/\s+/).filter(Boolean).length
    data.astro.frontmatter.minutes = Math.max(1, Math.round(cjk / 350 + latin / 220))
    data.astro.frontmatter.words = cjk + latin
  }
}
