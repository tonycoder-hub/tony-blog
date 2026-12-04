import sitemap from '@astrojs/sitemap'
import { defineConfig } from 'astro/config'
import rehypeKatex from 'rehype-katex'
import rehypeSlug from 'rehype-slug'
import remarkMath from 'remark-math'
import { siteConfig } from './src/config'
import { rehypeCodeCopyButton } from './src/plugins/rehype-code-copy-button.mjs'
import { rehypeEvidenceBadges } from './src/plugins/rehype-evidence-badges.mjs'
import { rehypeExternalLinks } from './src/plugins/rehype-external-links.mjs'
import { rehypeGithubAlerts } from './src/plugins/rehype-github-alerts.mjs'
import { rehypeHeadingAnchor } from './src/plugins/rehype-heading-anchor.mjs'
import { rehypeImageProcessor } from './src/plugins/rehype-image-processor.mjs'
import { remarkReadingTime } from './src/plugins/remark-reading-time.mjs'

export default defineConfig({
  site: siteConfig.url,
  trailingSlash: 'always',
  prefetch: { prefetchAll: true, defaultStrategy: 'hover' },
  integrations: [sitemap()],
  markdown: {
    remarkPlugins: [remarkMath, remarkReadingTime],
    rehypePlugins: [
      rehypeKatex, rehypeSlug, rehypeHeadingAnchor, rehypeGithubAlerts,
      rehypeEvidenceBadges, rehypeImageProcessor, rehypeExternalLinks, rehypeCodeCopyButton,
    ],
    syntaxHighlight: { type: 'shiki' },
    shikiConfig: { themes: { light: 'vitesse-light', dark: 'vitesse-dark' }, defaultColor: false },
  },
  vite: { build: { chunkSizeWarningLimit: 600 } },
  devToolbar: { enabled: false },
})
