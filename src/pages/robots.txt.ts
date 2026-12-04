import { siteConfig } from '@/config'

export function GET() {
  const robots = `User-agent: *\nAllow: /\n\nSitemap: ${siteConfig.url}/sitemap-index.xml\n`
  return new Response(robots, { headers: { 'Content-Type': 'text/plain; charset=utf-8' } })
}
