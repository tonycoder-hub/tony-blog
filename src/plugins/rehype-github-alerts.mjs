import { visit } from 'unist-util-visit'

const ALERT_META = {
  note: {
    label: 'NOTE',
    ariaLabel: '附注',
    shapes: [
      { tagName: 'circle', properties: { cx: '12', cy: '12', r: '9.5' } },
      { tagName: 'line', properties: { x1: '12', y1: '16', x2: '12', y2: '12' } },
      { tagName: 'line', properties: { x1: '12', y1: '8', x2: '12.01', y2: '8' } },
    ],
  },
  tip: {
    label: 'TIP',
    ariaLabel: '建议',
    shapes: [
      { tagName: 'path', properties: { d: 'M9 18h6' } },
      { tagName: 'path', properties: { d: 'M10 22h4' } },
      {
        tagName: 'path',
        properties: {
          d: 'M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.2 1.1 2h5.8c.1-.8.5-1.5 1.1-2A7 7 0 0 0 12 2Z',
        },
      },
    ],
  },
  important: {
    label: 'IMPORTANT',
    ariaLabel: '重要',
    shapes: [
      {
        tagName: 'path',
        properties: { d: 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z' },
      },
      { tagName: 'line', properties: { x1: '12', y1: '7.5', x2: '12', y2: '11.5' } },
      { tagName: 'line', properties: { x1: '12', y1: '14.5', x2: '12.01', y2: '14.5' } },
    ],
  },
  warning: {
    label: 'WARNING',
    ariaLabel: '注意',
    shapes: [
      {
        tagName: 'path',
        properties: {
          d: 'M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z',
        },
      },
      { tagName: 'line', properties: { x1: '12', y1: '9', x2: '12', y2: '13' } },
      { tagName: 'line', properties: { x1: '12', y1: '17', x2: '12.01', y2: '17' } },
    ],
  },
  caution: {
    label: 'CAUTION',
    ariaLabel: '警示',
    shapes: [
      {
        tagName: 'polygon',
        properties: {
          points: '7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2',
        },
      },
      { tagName: 'line', properties: { x1: '12', y1: '8', x2: '12', y2: '12' } },
      { tagName: 'line', properties: { x1: '12', y1: '16', x2: '12.01', y2: '16' } },
    ],
  },
}

const ALERT_MARKER_RE = /^\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\](?:[ \t]*\r?\n|[ \t]+|$)/i

function isWhitespaceText(node) {
  return node?.type === 'text' && node.value.trim() === ''
}

function createIconNode(type) {
  const meta = ALERT_META[type]
  return {
    type: 'element',
    tagName: 'svg',
    properties: {
      'className': ['callout-icon'],
      'viewBox': '0 0 24 24',
      'width': '14',
      'height': '14',
      'fill': 'none',
      'stroke': 'currentColor',
      'strokeWidth': '1.9',
      'strokeLinecap': 'round',
      'strokeLinejoin': 'round',
      'aria-hidden': 'true',
    },
    children: meta.shapes.map(shape => ({
      type: 'element',
      tagName: shape.tagName,
      properties: { ...shape.properties },
      children: [],
    })),
  }
}

export function rehypeGithubAlerts() {
  return (tree) => {
    visit(tree, 'element', (node) => {
      if (node.tagName !== 'blockquote' || !Array.isArray(node.children)) {
        return
      }

      const firstElementIndex = node.children.findIndex(child => child.type === 'element')
      if (firstElementIndex === -1) {
        return
      }

      const firstParagraph = node.children[firstElementIndex]
      if (firstParagraph.tagName !== 'p' || !Array.isArray(firstParagraph.children) || firstParagraph.children.length === 0) {
        return
      }

      const firstChild = firstParagraph.children[0]
      if (firstChild?.type !== 'text') {
        return
      }

      const match = firstChild.value.match(ALERT_MARKER_RE)
      if (!match) {
        return
      }

      const type = match[1].toLowerCase()
      const meta = ALERT_META[type]
      if (!meta) {
        return
      }

      const remainder = firstChild.value.slice(match[0].length)
      if (remainder) {
        firstChild.value = remainder
      }
      else {
        firstParagraph.children.shift()
      }

      // Remove leading <br> or leading blank text left after `> [!NOTE]  \n> ...`
      while (firstParagraph.children.length > 0) {
        const head = firstParagraph.children[0]
        if (head.type === 'element' && head.tagName === 'br') {
          firstParagraph.children.shift()
        }
        else if (head.type === 'text' && head.value.trim() === '') {
          firstParagraph.children.shift()
        }
        else {
          break
        }
      }

      // Drop empty first paragraph (e.g. `> [!NOTE]\n>\n> Body`)
      const bodyChildren = [...node.children]
      if (firstParagraph.children.length === 0) {
        bodyChildren.splice(firstElementIndex, 1)
      }

      // Trim leading/trailing whitespace-only text nodes in body wrapper
      while (bodyChildren.length > 0 && isWhitespaceText(bodyChildren[0])) {
        bodyChildren.shift()
      }
      while (bodyChildren.length > 0 && isWhitespaceText(bodyChildren[bodyChildren.length - 1])) {
        bodyChildren.pop()
      }

      const titleNode = {
        type: 'element',
        tagName: 'div',
        properties: {
          'className': ['callout-title'],
          'data-pagefind-ignore': '',
        },
        children: [
          createIconNode(type),
          {
            type: 'element',
            tagName: 'span',
            properties: {},
            children: [{ type: 'text', value: meta.label }],
          },
        ],
      }

      const bodyNode = {
        type: 'element',
        tagName: 'div',
        properties: {
          className: ['callout-body'],
        },
        children: bodyChildren,
      }

      node.tagName = 'aside'
      node.properties = {
        'className': ['callout', `callout-${type}`],
        'data-callout': type,
        'aria-label': meta.ariaLabel,
      }
      node.children = [titleNode, bodyNode]
    })
  }
}
