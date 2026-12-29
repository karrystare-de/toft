// The saved views of the Knowledge home. They are those of Artifacts, of documents alone: one that is saved
// here shows there too, and one of there shows here when this list can show all that it says.
import { pageIn } from '../../levels'
import { filteredBy, type Place } from '../../looking'
import type { View } from '../artifacts/shapes'
import { placeOfView } from '../artifacts/views'

/** The filters of the Knowledge home. */
export const PICKED = ['kind', 'without_kind', 'stage', 'level', 'status', 'tags'] as const
export const FILTERS = ['title', ...PICKED] as const
export type Filters = Record<(typeof FILTERS)[number] | 'sort', string>

/** The kind that one press leaves out: one is made each day. */
export const DAILY = 'daily log'
const ONE = ['kind', 'without_kind', 'stage', 'status', 'level'] // of these the list takes one at a time
const KNOWN = new Set(['type', 'name', 'tags', ...ONE])
const textOf = (value: unknown): string => (Array.isArray(value) ? value.join(',') : value === null || value === undefined ? '' : String(value))

/** The filters that show `view` here; null when it is of other things too, or says something that this
 * list has no filter or no order for. */
export function filtersOf({ filter, sort }: Pick<View, 'filter' | 'sort'>, level: string): Filters | null {
  const said = Object.fromEntries(Object.entries(filter).map(([name, value]) => [name, textOf(value)]).filter(([, value]) => value)) as Record<string, string>
  if (said.type !== 'document' || Object.keys(said).some((name) => !KNOWN.has(name)) || ONE.some((name) => said[name]?.includes(','))) return null
  if (said.without_kind && said.without_kind !== DAILY) return null
  if (sort && sort !== 'name' && sort !== '-updated_at') return null
  // the list reads every level it can when none is picked; a view that names none reads its own
  const of = said.level === 'all' || level === 'personal' ? '' : said.level ?? 'tenant'
  return {
    title: said.name ?? '', kind: said.kind ?? '', without_kind: said.without_kind ?? '', stage: said.stage ?? '', level: of,
    status: said.status === 'active' ? '' : said.status ?? '', tags: said.tags ?? '', sort: sort === 'name' ? 'title' : '',
  }
}
/** The view that the list shows now, to be saved. It has no columns: these are the list's own. */
export function viewOf({ title, sort, level, ...others }: Filters): Pick<View, 'filter' | 'columns' | 'sort'> {
  const said = { type: 'document', level: level || 'all', name: title, ...others }
  return { filter: Object.fromEntries(Object.entries(said).filter(([, value]) => value)), columns: [], sort: sort === 'title' ? 'name' : null }
}
/** Why what the list shows is no view; null when it is one. */
export function whyNoView(filters: Filters): string | null {
  if (filters.status === 'trashed') return 'A view finds nothing in the trash'
  return Object.values(filters).some(Boolean) ? null : 'Pick a filter or an order first: this is the whole list'
}
export const shows = (filters: Filters, view: View, level: string): boolean => {
  const its = filtersOf(view, level)
  return !!its && Object.entries(its).every(([name, value]) => filters[name as keyof Filters] === value)
}

/** Where a view opens from elsewhere: one that was saved on the Knowledge home there, any other on
 * Artifacts, which always keeps the columns too. */
export function placeOf(view: View, level: string): Place {
  const its = view.columns.length ? null : filtersOf(view, level)
  if (!its) return placeOfView(view, level)
  const { title, ...picked } = its
  return filteredBy(pageIn(level, 'knowledge'), Object.fromEntries(Object.entries(picked).filter(([, value]) => value)), title ? { title } : {})
}
