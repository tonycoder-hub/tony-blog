import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { basename, dirname, extname, join } from 'node:path'
import process from 'node:process'

const today = new Date().toISOString().slice(0, 10)
const rawPath = process.argv[2] ?? `${today}-untitled`
const baseName = basename(rawPath).replace(/\.(md|mdx)$/i, '')
const fullPath = join('src/content/posts', /\.(md|mdx)$/i.test(extname(rawPath)) ? rawPath : `${rawPath}.md`)

if (existsSync(fullPath)) { console.error(`File already exists: ${fullPath}`); process.exit(1) }
mkdirSync(dirname(fullPath), { recursive: true })
writeFileSync(fullPath, `---\ntitle: "${baseName}"\npublished: ${today}\ndescription: ""\ntags: []\nseries: ""\nsource: "original"\nfeatured: false\ndraft: true\nlang: zh\n---\n\n`)
console.log(`Post created: ${fullPath}`)
