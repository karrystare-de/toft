// Where an artifact opens: on the page made for its type, or on its own.
import { pageIn } from '../../levels'

const PAGES: Record<string, string> = { document: 'documents', task: 'tasks' }
/** Whether a page is made for what is of this type. */
export const hasPage = (type: string | null): boolean => !!type && Object.hasOwn(PAGES, type)
export const openIn = (level: string | null, { id, type }: { id: string; type: string | null }): string =>
  pageIn(level, (type && hasPage(type) && PAGES[type]) || 'artifacts', id)
