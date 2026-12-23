// Where an artifact opens: on the page made for its type, or on its own.
import { pageIn } from '../../levels'

const PAGES: Record<string, string> = { document: 'documents' }
export const openIn = (level: string | null, { id, type }: { id: string; type: string | null }): string =>
  pageIn(level, (type && PAGES[type]) || 'artifacts', id)
