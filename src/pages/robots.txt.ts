import { siteConfig } from '@/config'

export function GET() {
  const robots = [
    'User-agent: *',
    'Allow: /',
    '',
    `Sitemap: ${siteConfig.url}/sitemap-index.xml`,
    '',
  ].join('\n')

  return new Response(robots, {
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
    },
  })
}
