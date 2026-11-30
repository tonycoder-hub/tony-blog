import { visit } from 'unist-util-visit'

const zoomIconNode = {
  type: 'element',
  tagName: 'svg',
  properties: {
    'viewBox': '0 0 24 24',
    'width': '13',
    'height': '13',
    'fill': 'none',
    'stroke': 'currentColor',
    'strokeWidth': '2',
    'strokeLinecap': 'round',
    'strokeLinejoin': 'round',
    'aria-hidden': 'true',
  },
  children: [
    {
      type: 'element',
      tagName: 'polyline',
      properties: { points: '15 3 21 3 21 9' },
      children: [],
    },
    {
      type: 'element',
      tagName: 'polyline',
      properties: { points: '9 21 3 21 3 15' },
      children: [],
    },
    {
      type: 'element',
      tagName: 'line',
      properties: { x1: '21', y1: '3', x2: '14', y2: '10' },
      children: [],
    },
    {
      type: 'element',
      tagName: 'line',
      properties: { x1: '3', y1: '21', x2: '10', y2: '14' },
      children: [],
    },
  ],
}

function isDiagramSource(src = '') {
  const clean = String(src).split('?')[0].split('#')[0].toLowerCase()
  return clean.endsWith('.svg') || clean.includes('/diagrams/')
}

function buildFigure(imgNode, isInGallery = false) {
  const src = String(imgNode.properties?.src || '')
  const altText = String(imgNode.properties?.alt || '').trim()
  const shouldSkipCaption = !altText || altText.startsWith('_')
  const captionText = shouldSkipCaption ? '' : altText
  const isDiagram = isDiagramSource(src) && !isInGallery

  imgNode.properties = {
    ...imgNode.properties,
    loading: imgNode.properties?.loading || 'lazy',
    decoding: imgNode.properties?.decoding || 'async',
  }

  const stageChildren = [imgNode]

  const stageNode = {
    type: 'element',
    tagName: 'div',
    properties: {
      'className': [isDiagram ? 'diagram-stage' : 'prose-image-stage'],
      'role': 'button',
      'tabIndex': 0,
      'aria-label': captionText
        ? `点击全屏放大查看：${captionText}`
        : '点击全屏放大查看图片',
      'data-lightbox-trigger': 'true',
      'data-lightbox-src': src,
      'data-lightbox-caption': captionText,
      'data-lightbox-diagram': isDiagram ? 'true' : 'false',
    },
    children: stageChildren,
  }

  const figureChildren = [stageNode]
  if (isDiagram) {
    const captionChildren = []
    if (captionText) {
      captionChildren.push({
        type: 'element',
        tagName: 'span',
        properties: { className: ['diagram-caption-text'] },
        children: [{ type: 'text', value: captionText }],
      })
    }
    captionChildren.push({
      type: 'element',
      tagName: 'button',
      properties: {
        'type': 'button',
        'className': ['diagram-zoom-btn'],
        'data-lightbox-trigger': 'true',
        'data-lightbox-src': src,
        'data-lightbox-caption': captionText,
        'data-lightbox-diagram': 'true',
      },
      children: [
        zoomIconNode,
        {
          type: 'element',
          tagName: 'span',
          properties: {},
          children: [{ type: 'text', value: '放大细看' }],
        },
      ],
    })
    figureChildren.push({
      type: 'element',
      tagName: 'figcaption',
      properties: { className: ['diagram-caption-bar'] },
      children: captionChildren,
    })
  }
  else if (captionText) {
    figureChildren.push({
      type: 'element',
      tagName: 'figcaption',
      properties: {
        className: ['prose-caption'],
      },
      children: [{ type: 'text', value: captionText }],
    })
  }

  return {
    type: 'element',
    tagName: 'figure',
    properties: isInGallery
      ? { className: ['gallery-item'] }
      : isDiagram
        ? { 'className': ['diagram-figure'], 'data-diagram': 'true' }
        : { className: ['prose-figure'] },
    children: figureChildren,
  }
}

export function rehypeImageProcessor() {
  return (tree) => {
    visit(tree, 'element', (node, index, parent) => {
      if (node.tagName !== 'p' || !node.children || node.children.length === 0 || !parent) {
        return
      }

      const imgNodes = []
      for (const child of node.children) {
        if (child.tagName === 'img') {
          imgNodes.push(child)
        }
        else if (child.type !== 'text' || child.value.trim() !== '') {
          return
        }
      }

      if (imgNodes.length === 0) {
        return
      }

      const isInGallery = parent?.properties?.className?.includes('gallery-container')

      if (isInGallery) {
        const figures = imgNodes.map(imgNode => buildFigure(imgNode, true))
        parent.children.splice(index, 1, ...figures)
        return
      }

      if (imgNodes.length === 1) {
        const figure = buildFigure(imgNodes[0], false)
        node.tagName = figure.tagName
        node.properties = figure.properties
        node.children = figure.children
        return
      }

      const figures = imgNodes.map(imgNode => buildFigure(imgNode, false))
      parent.children.splice(index, 1, ...figures)
    })
  }
}
