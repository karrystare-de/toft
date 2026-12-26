// A lake's table in SQL, as `dataset.fetch_*(sql=...)` and the Scratch page read it.
import { bare } from './words'

/** The words that DuckDB does not take for a lake's alias without quotes: its reserved ones and those of
 * its types and functions. `plugins/dataset/tests/test_sql_versions.py` holds them against DuckDB itself. */
const TAKEN = new Set(`
all analyse analyze and anti any array as asc asof asymmetric at authorization binary both by case cast check
collate collation column concurrently constraint create cross default deferrable desc describe distinct do else
end except false fetch for foreign freeze from full glob group having ilike in initially inner
intersect into is isnull join lambda lateral leading left like limit map natural not notnull null offset on only
or order outer overlaps pivot pivot_longer pivot_wider placing positional primary qualify references returning
right select semi show similar some struct summarize symmetric table tablesample then to trailing true try_cast
union unique unpack unpivot using variadic verbose when where window with
`.trim().split(/\s+/))
const PLAIN = /^[a-z_][a-z0-9_]*$/

/** The table's name in a statement, at `version` when that is given: `sales.orders`, `sales."orders@3"`.
 * A lake's alias and a table's name hold no quote, no dot and no `@`. */
export function inSql(table: string, version?: number): string {
  const [lake = '', ...rest] = bare(table).split('.')
  const name = rest.join('.')
  const alias = PLAIN.test(lake) && !TAKEN.has(lake) ? lake : `"${lake}"`
  // after the dot DuckDB takes every word for a name
  return `${alias}.${version === undefined && PLAIN.test(name) ? name : `"${name}${version === undefined ? '' : `@${version}`}"`}`
}
