export function escapeHtml(input: string): string {
  return String(input || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

/**
 * Renders title HTML with signature ~~strikethrough~~ words converted
 * into subtle editorial <del class="title-del"> spans.
 */
export function formatTitleHtml(raw: string): string {
  const escaped = escapeHtml(raw)
  return escaped.replace(/~~([^~]+)~~/g, '<del class="title-del">$1</del>')
}

/**
 * Strips ~~strikethrough~~ delimiters for <title>, og:title, RSS <title>,
 * aria-labels, and Pagefind metadata so bare `~~` never appears.
 */
export function stripTitleMarkup(raw: string): string {
  return String(raw || '')
    .replace(/~~([^~]+)~~/g, '$1')
    .replace(/~~/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}
