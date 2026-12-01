const EVIDENCE_PATTERN = /【(实测\s*\+\s*代码|实测|源码|推断|未验证)】/g

const SKIP_TAGS = new Set([
  'pre',
  'code',
  'kbd',
  'samp',
  'script',
  'style',
  'textarea',
  'svg',
  'math',
  'noscript',
])

const SKIP_CLASSES = new Set([
  'evidence-badge',
  'katex',
  'katex-display',
  'code-block-wrapper',
])

const BADGE_SPECS = {
  '实测+代码': {
    variant: 'verified-code',
    label: '实测 + 代码',
    title: '证据口径：一手实测与源码交叉印证',
  },
  '实测': {
    variant: 'verified',
    label: '实测',
    title: '证据口径：一手实测验证',
  },
  '源码': {
    variant: 'source',
    label: '源码',
    title: '证据口径：源码静态核验',
  },
  '推断': {
    variant: 'inferred',
    label: '推断',
    title: '证据口径：基于上下文的工程推断',
  },
  '未验证': {
    variant: 'unverified',
    label: '未验证',
    title: '证据口径：尚未实测验证',
  },
}

function shouldSkipElement(node) {
  if (SKIP_TAGS.has(node.tagName)) {
    return true
  }
  const className = node.properties?.className
  if (Array.isArray(className)) {
    return className.some(cls => SKIP_CLASSES.has(cls))
  }
  if (typeof className === 'string') {
    return className.split(/\s+/).some(cls => SKIP_CLASSES.has(cls))
  }
  return false
}

function splitEvidenceTokens(value) {
  EVIDENCE_PATTERN.lastIndex = 0
  const nodes = []
  let lastIndex = 0
  let matched = false

  let match = EVIDENCE_PATTERN.exec(value)
  while (match !== null) {
    const compactKey = match[1].replace(/\s+/g, '')
    const spec = BADGE_SPECS[compactKey]

    if (spec) {
      matched = true
      if (match.index > lastIndex) {
        nodes.push({ type: 'text', value: value.slice(lastIndex, match.index) })
      }
      nodes.push({
        type: 'element',
        tagName: 'span',
        properties: {
          'className': ['evidence-badge', `evidence-${spec.variant}`],
          'data-evidence': spec.variant,
          'title': spec.title,
        },
        children: [{ type: 'text', value: spec.label }],
      })
      lastIndex = match.index + match[0].length
    }

    match = EVIDENCE_PATTERN.exec(value)
  }

  if (!matched) {
    return null
  }

  if (lastIndex < value.length) {
    nodes.push({ type: 'text', value: value.slice(lastIndex) })
  }

  return nodes
}

function transformChildren(node) {
  if (!Array.isArray(node.children) || node.children.length === 0) {
    return
  }

  let changed = false
  const nextChildren = []

  for (const child of node.children) {
    if (child.type === 'text' && child.value.includes('【')) {
      const replacement = splitEvidenceTokens(child.value)
      if (replacement) {
        changed = true
        nextChildren.push(...replacement)
        continue
      }
    }
    else if (child.type === 'element' && !shouldSkipElement(child)) {
      transformChildren(child)
    }

    nextChildren.push(child)
  }

  if (changed) {
    node.children = nextChildren
  }
}

export function rehypeEvidenceBadges() {
  return (tree) => {
    transformChildren(tree)
  }
}
