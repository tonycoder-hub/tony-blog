import { toString } from 'mdast-util-to-string'
import getReadingTime from 'reading-time'

export function remarkReadingTime() {
  return (tree, { data }) => {
    const text = toString(tree) || ''
    const cjkChars = (text.match(/[\u4E00-\u9FFF\u3400-\u4DBF\u3040-\u30FF\uAC00-\uD7AF]/g) || []).length
    const nonCjkText = text.replace(/[\u4E00-\u9FFF\u3400-\u4DBF\u3040-\u30FF\uAC00-\uD7AF]/g, ' ')
    const latinWords = getReadingTime(nonCjkText).words
    const estimatedMinutes = Math.max(1, Math.round(cjkChars / 350 + latinWords / 220))

    data.astro.frontmatter.minutes = estimatedMinutes
    data.astro.frontmatter.words = cjkChars + latinWords
  }
}
