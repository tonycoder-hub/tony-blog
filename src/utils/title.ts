const HTML_MAP: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }
export const escapeHtml = (input: string) => String(input || '').replace(/[&<>"']/g, ch => HTML_MAP[ch])
export const formatTitleHtml = (raw: string) => escapeHtml(raw).replace(/~~([^~]+)~~/g, '<del class="title-del">$1</del>')
export const stripTitleMarkup = (raw: string) => String(raw || '').replace(/~~([^~]+)~~/g, '$1').replace(/~~/g, '').replace(/\s+/g, ' ').trim()
