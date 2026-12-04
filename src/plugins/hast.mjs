export const txt = value => ({ type: 'text', value })

export const el = (tagName, properties = {}, ...children) => ({
  type: 'element',
  tagName,
  properties,
  children: children.flat().filter(Boolean),
})

export const svgIcon = (size, shapes, extra = {}) => el('svg', {
  viewBox: '0 0 24 24',
  width: String(size),
  height: String(size),
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: '1.9',
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': 'true',
  ...extra,
}, shapes.map(([tag, props]) => el(tag, props)))
