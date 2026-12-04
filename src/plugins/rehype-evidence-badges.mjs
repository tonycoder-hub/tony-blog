import { el, txt } from './hast.mjs'

const EVIDENCE_RE = /【(实测\s*\+\s*代码|实测|源码|推断|未验证)】/g
const SKIP_TAGS = new Set(['pre', 'code', 'kbd', 'samp', 'script', 'style', 'textarea', 'svg', 'math', 'noscript'])
const SKIP_CLASSES = new Set(['evidence-badge', 'katex', 'katex-display', 'code-block-wrapper'])
const SPECS = {
  '实测+代码': ['verified-code', '实测 + 代码', '证据口径：一手实测与源码交叉印证'],
  '实测': ['verified', '实测', '证据口径：一手实测验证'],
  '源码': ['source', '源码', '证据口径：源码静态核验'],
  '推断': ['inferred', '推断', '证据口径：基于上下文的工程推断'],
  '未验证': ['unverified', '未验证', '证据口径：尚未实测验证'],
}

function shouldSkip(node) {
  if (SKIP_TAGS.has(node.tagName)) return true
  const cls = node.properties?.className
  const list = Array.isArray(cls) ? cls : typeof cls === 'string' ? cls.split(/\s+/) : []
  return list.some(c => SKIP_CLASSES.has(c))
}

function splitTokens(value) {
  EVIDENCE_RE.lastIndex = 0
  const out = []
  let last = 0
  for (let m; (m = EVIDENCE_RE.exec(value)) !== null;) {
    const spec = SPECS[m[1].replace(/\s+/g, '')]
    if (!spec) continue
    if (m.index > last) out.push(txt(value.slice(last, m.index)))
    out.push(el('span', { className: ['evidence-badge', `evidence-${spec[0]}`], 'data-evidence': spec[0], title: spec[2] }, txt(spec[1])))
    last = m.index + m[0].length
  }
  if (!out.length) return null
  if (last < value.length) out.push(txt(value.slice(last)))
  return out
}

function walk(node) {
  if (!Array.isArray(node.children) || !node.children.length) return
  let changed = false
  const next = []
  for (const child of node.children) {
    if (child.type === 'text' && child.value.includes('【')) {
      const repl = splitTokens(child.value)
      if (repl) { changed = true; next.push(...repl); continue }
    } else if (child.type === 'element' && !shouldSkip(child)) {
      walk(child)
    }
    next.push(child)
  }
  if (changed) node.children = next
}

export function rehypeEvidenceBadges() {
  return tree => walk(tree)
}
