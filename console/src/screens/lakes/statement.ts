// A lake's table in SQL, as `dataset.fetch_*(sql=...)` and the Scratch page read it.
import { nameIn } from '../../editor/sqlwords'
import { visible } from '../../text'
import type { Rule, RuleQuery, Table } from './shapes'
import { bare } from './words'

/** The table's name in a statement, at `version` when that is given: `sales.orders`, `sales."orders@3"`.
 * A lake's alias and a table's name hold no quote, no dot and no `@`. */
export function inSql(table: string, version?: number): string {
  const [lake = '', ...rest] = bare(table).split('.')
  const name = rest.join('.')
  return `${nameIn(lake, 'duckdb')}.${version === undefined ? nameIn(name, 'duckdb', true) : `"${name}@${version}"`}`
}

/** The archived lake that a statement would have to read of `names`, which it can't; null when there is none. */
export const archivedOf = (names: (string | null)[], { archived_lakes: archived }: Table): string | null =>
  names.map((name) => name?.split('.')[0] ?? '').find((lake) => archived.includes(lake)) ?? null
/** Why no statement reads the table; null where one can. A table of personal's says so in its own way. */
export function whyNoSql(table: Table): string | null {
  const lake = archivedOf([table.table], table)
  return lake && `The lake ${visible(lake)} is archived, and a statement reads the active lakes alone`
}

/** Those that say something of the table as a whole: no row breaks one, so none is to be found. */
const OF_THE_WHOLE = new Set(['row_count', 'columns'])
export const hasRows = ({ type }: Rule): boolean => !OF_THE_WHOLE.has(type)
/** What the rows of the statement are, where they are no rows of the table. */
const FINDS: Readonly<Record<string, string>> = {
  unique: 'each value that is there more than once, and how often',
  freshness: 'the newest of them all, when it is older than the rule allows',
}
/** The statement that finds the rows that break a rule, under a comment that says which rows those are. */
export function finds(table: string, { place, type }: Rule, { sql, version, others }: RuleQuery): string {
  const said = [
    `${table}, version ${version}: the rows that break rule ${place} (${type})`,
    ...(FINDS[type] ? [FINDS[type]] : []),
    ...others.map((other) => `${other} is read as it is now`),
  ]
  return [...said.map((line) => `-- ${line}`), sql].join('\n')
}
