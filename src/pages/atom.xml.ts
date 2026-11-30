import { renderAtomResponse } from '@/utils/feed'

export async function GET() {
  return renderAtomResponse()
}
