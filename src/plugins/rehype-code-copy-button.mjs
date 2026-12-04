import { SKIP, visit } from 'unist-util-visit'
import { el, svgIcon, txt } from './hast.mjs'

const copyIcon = svgIcon(13, [
  ['rect', { x: '9', y: '9', width: '13', height: '13', rx: '2', ry: '2' }],
  ['path', { d: 'M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1' }],
], { className: ['icon-copy'], strokeWidth: '1.8' })

const checkIcon = svgIcon(13, [['polyline', { points: '20 6 9 17 4 12' }]], {
  className: ['icon-check'], strokeWidth: '2.2',
})

const LANG_LABELS = {
  ts: 'TypeScript', tsx: 'TSX', js: 'JavaScript', jsx: 'JSX', mjs: 'ESM',
  sh: 'Shell', bash: 'Bash', zsh: 'Zsh', py: 'Python', python: 'Python',
  rs: 'Rust', rust: 'Rust', go: 'Go', yaml: 'YAML', yml: 'YAML', json: 'JSON',
  toml: 'TOML', md: 'Markdown', mdx: 'MDX', html: 'HTML', css: 'CSS',
  sql: 'SQL', caddy: 'Caddyfile', text: 'Text', plaintext: 'Text',
}

export function rehypeCodeCopyButton() {
  return tree => visit(tree, 'element', (node, index, parent) => {
    if (node.tagName !== 'pre' || node.children?.[0]?.tagName !== 'code' || !parent || node._hasCopyButton) return
    node._hasCopyButton = true
    const rawLang = String(node.properties?.dataLanguage || '').toLowerCase()
    const displayLang = LANG_LABELS[rawLang] || (rawLang ? rawLang.toUpperCase() : 'CODE')
    parent.children[index] = el('div', { className: ['code-block-wrapper'], 'data-language': rawLang || 'text' },
      el('div', { className: ['code-block-bar'], 'data-pagefind-ignore': '' },
        el('span', { className: ['code-lang-badge'] }, txt(displayLang)),
        el('button', { className: ['code-copy-button'], type: 'button', 'aria-label': '复制代码' },
          copyIcon, checkIcon, el('span', { className: ['copy-label'] }, txt('复制'))),
      ),
      node,
    )
    return SKIP
  })
}
