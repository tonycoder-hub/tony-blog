import { visit } from 'unist-util-visit'
import { el, svgIcon, txt } from './hast.mjs'

const ALERTS = {
  note: ['NOTE', '附注', [['circle', { cx: '12', cy: '12', r: '9.5' }], ['line', { x1: '12', y1: '16', x2: '12', y2: '12' }], ['line', { x1: '12', y1: '8', x2: '12.01', y2: '8' }]]],
  tip: ['TIP', '建议', [['path', { d: 'M9 18h6' }], ['path', { d: 'M10 22h4' }], ['path', { d: 'M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.2 1.1 2h5.8c.1-.8.5-1.5 1.1-2A7 7 0 0 0 12 2Z' }]]],
  important: ['IMPORTANT', '重要', [['path', { d: 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z' }], ['line', { x1: '12', y1: '7.5', x2: '12', y2: '11.5' }], ['line', { x1: '12', y1: '14.5', x2: '12.01', y2: '14.5' }]]],
  warning: ['WARNING', '注意', [['path', { d: 'M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z' }], ['line', { x1: '12', y1: '9', x2: '12', y2: '13' }], ['line', { x1: '12', y1: '17', x2: '12.01', y2: '17' }]]],
  caution: ['CAUTION', '警示', [['polygon', { points: '7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2' }], ['line', { x1: '12', y1: '8', x2: '12', y2: '12' }], ['line', { x1: '12', y1: '16', x2: '12.01', y2: '16' }]]],
}
const MARKER_RE = /^\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\](?:[ \t]*\r?\n|[ \t]+|$)/i
const isBlank = n => n?.type === 'text' && n.value.trim() === ''

export function rehypeGithubAlerts() {
  return tree => visit(tree, 'element', (node) => {
    if (node.tagName !== 'blockquote' || !Array.isArray(node.children)) return
    const firstIdx = node.children.findIndex(c => c.type === 'element')
    const p = node.children[firstIdx]
    const first = p?.tagName === 'p' ? p.children?.[0] : null
    const match = first?.type === 'text' ? first.value.match(MARKER_RE) : null
    if (!match) return

    const type = match[1].toLowerCase()
    const [label, ariaLabel, shapes] = ALERTS[type]
    const rest = first.value.slice(match[0].length)
    if (rest) first.value = rest
    else p.children.shift()

    while (p.children.length && ((p.children[0].type === 'element' && p.children[0].tagName === 'br') || isBlank(p.children[0]))) {
      p.children.shift()
    }
    const body = [...node.children]
    if (!p.children.length) body.splice(firstIdx, 1)
    while (body.length && isBlank(body[0])) body.shift()
    while (body.length && isBlank(body[body.length - 1])) body.pop()

    node.tagName = 'aside'
    node.properties = { className: ['callout', `callout-${type}`], 'data-callout': type, 'aria-label': ariaLabel }
    node.children = [
      el('div', { className: ['callout-title'], 'data-pagefind-ignore': '' }, svgIcon(14, shapes, { className: ['callout-icon'] }), el('span', {}, txt(label))),
      el('div', { className: ['callout-body'] }, body),
    ]
  })
}
