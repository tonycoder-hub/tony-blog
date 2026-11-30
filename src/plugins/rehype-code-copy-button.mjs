import { SKIP, visit } from 'unist-util-visit'

const copyIcon = {
  type: 'element',
  tagName: 'svg',
  properties: {
    'className': ['icon-copy'],
    'viewBox': '0 0 24 24',
    'width': '13',
    'height': '13',
    'fill': 'none',
    'stroke': 'currentColor',
    'strokeWidth': '1.8',
    'strokeLinecap': 'round',
    'strokeLinejoin': 'round',
    'aria-hidden': 'true',
  },
  children: [
    {
      type: 'element',
      tagName: 'rect',
      properties: { x: '9', y: '9', width: '13', height: '13', rx: '2', ry: '2' },
      children: [],
    },
    {
      type: 'element',
      tagName: 'path',
      properties: { d: 'M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1' },
      children: [],
    },
  ],
}

const checkIcon = {
  type: 'element',
  tagName: 'svg',
  properties: {
    'className': ['icon-check'],
    'viewBox': '0 0 24 24',
    'width': '13',
    'height': '13',
    'fill': 'none',
    'stroke': 'currentColor',
    'strokeWidth': '2.2',
    'strokeLinecap': 'round',
    'strokeLinejoin': 'round',
    'aria-hidden': 'true',
  },
  children: [
    {
      type: 'element',
      tagName: 'polyline',
      properties: { points: '20 6 9 17 4 12' },
      children: [],
    },
  ],
}

const LANG_LABELS = {
  ts: 'TypeScript',
  tsx: 'TSX',
  js: 'JavaScript',
  jsx: 'JSX',
  mjs: 'ESM',
  sh: 'Shell',
  bash: 'Bash',
  zsh: 'Zsh',
  py: 'Python',
  python: 'Python',
  rs: 'Rust',
  rust: 'Rust',
  go: 'Go',
  yaml: 'YAML',
  yml: 'YAML',
  json: 'JSON',
  toml: 'TOML',
  md: 'Markdown',
  mdx: 'MDX',
  html: 'HTML',
  css: 'CSS',
  sql: 'SQL',
  caddy: 'Caddyfile',
  text: 'Text',
  plaintext: 'Text',
}

export function rehypeCodeCopyButton() {
  return (tree) => {
    visit(tree, 'element', (node, index, parent) => {
      if (node.tagName !== 'pre' || node.children?.[0]?.tagName !== 'code' || !parent) {
        return
      }

      if (node._hasCopyButton) {
        return
      }

      node._hasCopyButton = true

      const rawLang = String(node.properties?.dataLanguage || '').toLowerCase()
      const displayLang = LANG_LABELS[rawLang] || (rawLang ? rawLang.toUpperCase() : 'CODE')

      parent.children[index] = {
        type: 'element',
        tagName: 'div',
        properties: {
          'className': ['code-block-wrapper'],
          'data-language': rawLang || 'text',
        },
        children: [
          {
            type: 'element',
            tagName: 'div',
            properties: {
              'className': ['code-block-bar'],
              'data-pagefind-ignore': '',
            },
            children: [
              {
                type: 'element',
                tagName: 'span',
                properties: { className: ['code-lang-badge'] },
                children: [{ type: 'text', value: displayLang }],
              },
              {
                type: 'element',
                tagName: 'button',
                properties: {
                  'className': ['code-copy-button'],
                  'type': 'button',
                  'aria-label': '复制代码',
                },
                children: [
                  copyIcon,
                  checkIcon,
                  {
                    type: 'element',
                    tagName: 'span',
                    properties: { className: ['copy-label'] },
                    children: [{ type: 'text', value: '复制' }],
                  },
                ],
              },
            ],
          },
          node,
        ],
      }

      return SKIP
    })
  }
}
