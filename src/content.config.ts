import { glob } from 'astro/loaders'
import { z } from 'astro/zod'
import { defineCollection } from 'astro:content'

const optionalDate = z.preprocess(v => (v === '' || v === null ? undefined : v), z.coerce.date().optional())

const posts = defineCollection({
  loader: glob({ pattern: '**/*.{md,mdx}', base: './src/content/posts' }),
  schema: z.object({
    title: z.string(),
    published: z.coerce.date(),
    updated: optionalDate,
    description: z.string().default(''),
    tags: z.array(z.string()).default([]),
    series: z.string().optional(),
    featured: z.boolean().default(false),
    draft: z.boolean().default(false),
    lang: z.string().default('zh'),
    source: z.enum(['original', 'ai-compiled']).default('original'),
    ogImage: z.string().optional(),
  }),
})

const pages = defineCollection({
  loader: glob({ pattern: '**/*.{md,mdx}', base: './src/content/pages' }),
  schema: z.object({ title: z.string(), subtitle: z.string().optional().default(''), description: z.string().default(''), updated: optionalDate }),
})

export const collections = { posts, pages }
