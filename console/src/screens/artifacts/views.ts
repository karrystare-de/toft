// Saved views: a filter, columns and a sort of the artifacts list, by name. They are the filters
// of its page, so a view that is applied is a place like any other.
import { pageIn } from '../../levels'
import { filteredBy, type Place } from '../../looking'
import type { View } from './shapes'

/** The columns a list can show beside the name, by their names in the answer. */
export const COLUMNS: Record<string, string> = {
  type: 'Type', kind: 'Kind', stage: 'Stage', status: 'Status', classification: 'Classification',
  tags: 'Tags', links: 'Links', updated_at: 'Updated', created_at: 'Created', module: 'Module',
}
export const SHOWN = ['type', 'kind', 'stage', 'status', 'classification', 'tags', 'links', 'updated_at']
/** The filters of the list, `artifacts.find`'s params: those typed, and those picked. */
export const TYPED = ['text', 'name'] as const
export const PICKED = [
  'type', 'kind', 'without_kind', 'tags', 'level', 'stage', 'status', 'since', 'before', 'date', 'exact', 'unsorted', 'broken',
] as const
export const FILTERS = [...TYPED, ...PICKED]
export type Filters = Record<(typeof FILTERS)[number] | 'sort' | 'columns', string>

/** A filter's value as the page has it. */
const text = (value: unknown): string =>
  Array.isArray(value) ? value.join(',') : value === null || value === undefined ? '' : String(value)

/** The filters of `level`'s list that show `view`. The list reads every level it can when they
 * name none; a view that names none reads its own, as `find` does. */
export function filtersOf({ filter, columns, sort }: View, level: string): Filters {
  const own = level === 'personal' ? null : 'tenant'
  const all = {
    ...Object.fromEntries(FILTERS.map((name) => [name, filter[name]])),
    level: filter.level === 'all' ? null : (filter.level ?? own),
    sort,
    columns: columns.filter((name) => name !== 'name'),
  }
  return Object.fromEntries(Object.entries(all).map(([key, value]) => [key, text(value)])) as Filters
}

/** Where `level`'s list shows `view`. */
export function placeOfView(view: View, level: string): Place {
  const all = Object.entries(filtersOf(view, level)).filter(([, value]) => value)
  const some = (typed: boolean) => Object.fromEntries(all.filter(([name]) => TYPED.some((one) => one === name) === typed))
  return filteredBy(pageIn(level, 'artifacts'), some(false), some(true))
}

/** The view the list shows now, to be saved. */
export function viewOf(filters: Filters): Pick<View, 'filter' | 'columns' | 'sort'> {
  const { sort, columns, ...filter } = filters
  return {
    filter: Object.fromEntries(Object.entries({ ...filter, level: filter.level || 'all' }).filter(([, value]) => value)),
    columns: ['name', ...columnsOf(columns)],
    sort: sort || null,
  }
}

/** The columns of an address, in its order; the usual ones when it names none that there is. */
export function columnsOf(columns: string): string[] {
  const named = columns.split(',').filter((name) => name in COLUMNS)
  return named.length ? [...new Set(named)] : SHOWN
}

/** Whether the list shows `view`: the same filters, columns and sort, in any order. */
export function shows(filters: Filters, view: View, level: string): boolean {
  const said = (of: object) => JSON.stringify(Object.entries(of).sort(([a], [b]) => (a < b ? -1 : 1)))
  const of = (one: Partial<Filters>) => said({
    ...Object.fromEntries(Object.entries(one).filter(([, value]) => value)),
    columns: columnsOf(one.columns ?? '').join(','),
  })
  return of(filters) === of(filtersOf(view, level))
}
