// Saved views: a filter, columns and a sort of the artifacts list, by name. In the page's address
// they are what the list is asked for, so a view that is applied is an address like any other.
import type { LocationQueryRaw } from 'vue-router'
import type { View } from './shapes'

/** The columns a list can show beside the name, by their names in the answer. */
export const COLUMNS: Record<string, string> = {
  type: 'Type', kind: 'Kind', stage: 'Stage', status: 'Status', classification: 'Classification',
  tags: 'Tags', links: 'Links', updated_at: 'Updated', created_at: 'Created', module: 'Module',
}
export const SHOWN = ['type', 'kind', 'stage', 'status', 'classification', 'tags', 'links', 'updated_at']
/** The filters of the list: `artifacts.find`'s params. */
export const FILTERS = [
  'text', 'type', 'kind', 'tags', 'level', 'stage', 'status', 'since', 'before', 'date', 'name', 'exact',
  'unsorted', 'broken',
] as const
export type Filters = Record<(typeof FILTERS)[number] | 'sort' | 'columns', string>

/** A filter's value as the address has it. */
const text = (value: unknown): string =>
  Array.isArray(value) ? value.join(',') : value === null || value === undefined ? '' : String(value)

/** The query of `level`'s list that shows `view`. The list reads every level it can when its
 * address names none; a view that names none reads its own, as `find` does. */
export function queryOf({ filter, columns, sort }: View, level: string): LocationQueryRaw {
  const own = level === 'personal' ? null : 'tenant'
  const all = {
    ...Object.fromEntries(FILTERS.map((name) => [name, filter[name]])),
    level: filter.level === 'all' ? null : (filter.level ?? own),
    sort,
    columns: columns.filter((name) => name !== 'name'),
  }
  return Object.fromEntries(Object.entries(all).map(([key, value]) => [key, text(value)]).filter(([, value]) => value))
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
  return of(filters) === of(queryOf(view, level) as Partial<Filters>)
}
