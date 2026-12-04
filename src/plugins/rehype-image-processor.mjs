import { visit } from 'unist-util-visit'
import { el, svgIcon, txt } from './hast.mjs'

const zoomIcon = svgIcon(13, [
  ['polyline', { points: '15 3 21 3 21 9' }],
  ['polyline', { points: '9 21 3 21 3 15' }],
  ['line', { x1: '21', y1: '3', x2: '14', y2: '10' }],
  ['line', { x1: '3', y1: '21', x2: '10', y2: '14' }],
], { strokeWidth: '2' })

const isDiagramSrc = (src = '') => {
  const clean = String(src).split(/[?#]/)[0].toLowerCase()
  return clean.endsWith('.svg') || clean.includes('/diagrams/')
}

function buildFigure(imgNode) {
  const src = String(imgNode.properties?.src || '')
  const alt = String(imgNode.properties?.alt || '').trim()
  const caption = !alt || alt.startsWith('_') ? '' : alt
  const isDiagram = isDiagramSrc(src)

  imgNode.properties = { ...imgNode.properties, loading: imgNode.properties?.loading || 'lazy', decoding: imgNode.properties?.decoding || 'async' }
  const lbProps = { 'data-lightbox-trigger': 'true', 'data-lightbox-src': src, 'data-lightbox-caption': caption, 'data-lightbox-diagram': String(isDiagram) }
  const stage = el('div', {
    className: [isDiagram ? 'diagram-stage' : 'prose-image-stage'],
    role: 'button', tabIndex: 0,
    'aria-label': caption ? `点击全屏放大查看：${caption}` : '点击全屏放大查看图片',
    ...lbProps,
  }, imgNode)

  const figcaption = isDiagram
    ? el('figcaption', { className: ['diagram-caption-bar'] },
        caption && el('span', { className: ['diagram-caption-text'] }, txt(caption)),
        el('button', { type: 'button', className: ['diagram-zoom-btn'], ...lbProps }, zoomIcon, el('span', {}, txt('放大细看'))))
    : caption ? el('figcaption', { className: ['prose-caption'] }, txt(caption)) : null

  return el('figure', isDiagram ? { className: ['diagram-figure'], 'data-diagram': 'true' } : { className: ['prose-figure'] }, stage, figcaption)
}

export function rehypeImageProcessor() {
  return tree => visit(tree, 'element', (node, index, parent) => {
    if (node.tagName !== 'p' || !node.children?.length || !parent) return
    const imgs = []
    for (const c of node.children) {
      if (c.tagName === 'img') imgs.push(c)
      else if (c.type !== 'text' || c.value.trim() !== '') return
    }
    if (!imgs.length) return
    if (imgs.length === 1) Object.assign(node, buildFigure(imgs[0]))
    else parent.children.splice(index, 1, ...imgs.map(buildFigure))
  })
}
