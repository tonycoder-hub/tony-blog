/**
 * Create a new post with standard frontmatter
 * Usage: pnpm new-post <slug>
 */

import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { basename, dirname, extname, join } from 'node:path'
import process from 'node:process'

const rawPath = process.argv[2] ?? `${new Date().toISOString().slice(0, 10)}-untitled`
const baseName = basename(rawPath).replace(/\.(md|mdx)$/i, '')
const targetFile = /\.(md|mdx)$/i.test(extname(rawPath)) ? rawPath : `${rawPath}.md`
const fullPath = join('src/content/posts', targetFile)

if (existsSync(fullPath)) {
  console.error(`File already exists: ${fullPath}`)
  process.exit(1)
}

mkdirSync(dirname(fullPath), { recursive: true })

const today = new Date().toISOString().slice(0, 10)
const content = `---
title: "${baseName}"
published: ${today}
description: ""
tags: []
series: ""
source: "original"
featured: false
draft: true
lang: zh
---

`

writeFileSync(fullPath, content)
console.log(`Post created: ${fullPath}`)
