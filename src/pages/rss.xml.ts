import { renderRSSResponse } from '@/utils/feed'

export async function GET() {
  return renderRSSResponse()
}
