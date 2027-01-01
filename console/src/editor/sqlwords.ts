// The SQL that a box offers as it is typed (`names.ts`), those that are used most first, and which names
// need quotes. Only what helps to write a SELECT: a box runs nothing else.
//
// Where they are from, and what holds them:
//  - DuckDB is asked itself, `duckdb_keywords()` and `duckdb_functions()`: plugins/dataset/tests/test_sql_versions.py.
//  - SQLite reads a statement with each of them: tests/unit/console/test_sql_words.py. Its keywords: sqlite.org/lang_keywords.html.
//  - Oracle: its SQL Language Reference 19c, "Oracle SQL Reserved Words", "Functions" and "SELECT".
//  - PostgreSQL: its documentation, appendix C "SQL Key Words" (all but the "non-reserved"), chapters 7 and 9.

interface Words {
  /** Those that go together are one. */
  words: string
  functions: string
  /** What no name is without quotes. A word too many only means quotes that nobody needed. */
  reserved: string
}
const EVERY = {
  words: `select, from, where, and, or, not, in, is null, is not null, like, between, exists, join, left join, inner join,
    right join, full join, cross join, on, using, group by, order by, having, distinct, as, asc, desc, case, when, then, else, end,
    union all, union, intersect, with, null, cast, over, partition by, nulls first, nulls last, rows between, unbounded preceding,
    current row, unbounded following`,
  functions: `count, sum, avg, min, max, coalesce, round, lower, upper, trim, replace, substr, length, nullif, abs, row_number, rank,
    dense_rank, lag, lead, first_value, last_value, ntile, mod, ceil, floor`,
}
export const WORDS: Record<string, Words> = {
  oracle: {
    words: `sysdate, systimestamp, dual, rownum, fetch first, rows only, offset, minus, date, interval, connect by, start with, prior,
      level, within group, pivot, unpivot`,
    functions: `nvl, to_char, to_date, trunc, decode, listagg, to_number, to_timestamp, add_months, last_day, months_between, extract,
      instr, nvl2, greatest, least, lpad, rpad, regexp_like, regexp_replace, regexp_substr, median`,
    reserved: `access add all alter and any as asc audit between by char check cluster column column_value comment compress connect
      create current date decimal default delete desc distinct drop else exclusive exists file float for from grant group having
      identified immediate in increment index initial insert integer intersect into is level like lock long maxextents minus mlslabel
      mode modify nested_table_id noaudit nocompress not nowait null number of offline on online option or order pctfree prior public
      raw rename resource revoke row rowid rownum rows select session set share size smallint start successful synonym sysdate table
      then to trigger uid union unique update user validate values varchar varchar2 view whenever where with`,
  },
  postgres: {
    words: `limit, offset, ilike, except, true, false, current_date, current_timestamp, interval, date, timestamp, distinct on, lateral,
      with recursive, filter, any, fetch first, rows only`,
    functions: `now, date_trunc, to_char, to_date, extract, string_agg, concat, substring, greatest, least, age, date_part, array_agg,
      split_part, position, to_timestamp, generate_series, trunc, left, right, lpad, initcap, bool_or, bool_and, unnest,
      percentile_cont, regexp_replace, json_agg, jsonb_array_elements`,
    reserved: `all analyse analyze and any array as asc asymmetric authorization binary both case cast check collate collation column
      concurrently constraint create cross current_catalog current_date current_role current_schema current_time current_timestamp
      current_user default deferrable desc distinct do else end except false fetch for foreign freeze from full grant group having
      ilike in initially inner intersect into is isnull join lateral leading left like limit localtime localtimestamp natural not
      notnull null offset on only or order outer overlaps placing primary references returning right select session_user similar some
      symmetric system_user table tablesample then to trailing true union unique user using variadic verbose when where window with`,
  },
  sqlite: {
    words: `limit, offset, except, glob, true, false, current_date, current_timestamp, with recursive, filter`,
    functions: `date, datetime, strftime, ifnull, iif, group_concat, instr, julianday, unixepoch, time, json_extract, printf, typeof,
      total, ltrim, rtrim`,
    reserved: `abort action add after all alter always analyze and as asc attach autoincrement before begin between by cascade case cast
      check collate column commit conflict constraint create cross current current_date current_time current_timestamp database default
      deferrable deferred delete desc detach distinct do drop each else end escape except exclude exclusive exists explain fail filter
      first following for foreign from full generated glob group groups having if ignore immediate in index indexed initially inner
      insert instead intersect into is isnull join key last left like limit match materialized natural no not nothing notnull null
      nulls of offset on or order others outer over partition plan pragma preceding primary query raise range recursive references
      regexp reindex release rename replace restrict returning right rollback row rows savepoint select set table temp temporary then
      ties to transaction trigger unbounded union unique update using vacuum values view virtual when where window with without`,
  },
  duckdb: {
    words: `limit, offset, ilike, except, true, false, current_date, interval, date, timestamp, qualify, exclude, group by all,
      order by all, asof join, lateral, with recursive, filter, any, pivot, unpivot, try_cast`,
    functions: `date_trunc, strftime, now, date_diff, date_part, extract, string_agg, list, concat, substring, greatest, least,
      split_part, strptime, trunc, left, right, lpad, median, quantile_cont, arg_max, arg_min, any_value, approx_count_distinct,
      regexp_matches, regexp_replace, regexp_extract, unnest, generate_series, typeof`,
    reserved: `all analyse analyze and anti any array as asc asof asymmetric at authorization binary both by case cast check
      collate collation column concurrently constraint create cross default deferrable desc describe distinct do else
      end except false fetch for foreign freeze from full glob group having ilike in initially inner
      intersect into is isnull join lambda lateral leading left like limit map natural not notnull null offset on only
      or order outer overlaps pivot pivot_longer pivot_wider placing positional primary qualify references returning
      right select semi show similar some struct summarize symmetric table tablesample then to trailing true try_cast
      union unique unpack unpivot using variadic verbose when where window with`,
  },
}
const listed = (text: string): string[] => text.trim().split(/\s*,\s*/)

/** The words and the functions of `engine`; those that every engine has, when it is not known yet. */
export function wordsFor(engine: string): { words: string[]; functions: string[] } {
  const own = WORDS[engine]
  return { words: listed(own ? `${EVERY.words}, ${own.words}` : EVERY.words), functions: listed(own ? `${EVERY.functions}, ${own.functions}` : EVERY.functions) }
}

const RESERVED = Object.fromEntries(Object.entries(WORDS).map(([engine, { reserved }]) => [engine, new Set(reserved.trim().split(/\s+/))]))
/** Whether `engine` takes `word` for one of its own where a name is written without quotes. */
export const isReserved = (word: string, engine: string): boolean => !!RESERVED[engine]?.has(word.toLowerCase())
/** What a name is made of that is read as it is written: Oracle makes capitals of the letters of one without
 * quotes, PostgreSQL small ones, and the others don't look at the case. */
const PLAIN: Record<string, RegExp> = { oracle: /^[A-Z][A-Z0-9_$#]*$/, postgres: /^[a-z_][a-z0-9_$]*$/ }
const ANY_CASE = /^[A-Za-z_][A-Za-z0-9_]*$/
/** Whether two names of `engine` may differ by their case alone. */
export const isStrict = (engine: string): boolean => engine in PLAIN
/** How `engine` reads `name` where it stands without quotes. */
export const readAs = (name: string, engine: string): string => (engine === 'oracle' ? name.toUpperCase() : engine === 'postgres' ? name.toLowerCase() : name)
/** `name` as a statement on `engine` has it: in quotes where it would be read as another one without.
 * `isPart`: it stands behind a dot, where DuckDB takes every word for a name. */
export function nameIn(name: string, engine: string, isPart = false): string {
  const isPlain = (PLAIN[engine] ?? ANY_CASE).test(name) && (isPart && engine === 'duckdb' || !isReserved(name, engine))
  return isPlain ? name : `"${name.replaceAll('"', '""')}"`
}
/** The engine of a query over the lakes of its level, which runs with no profile. */
export const OVER_LAKES = 'lakes'
/** Whose SQL a query of `engine` is written in: DuckDB's, when it is over the lakes. */
export const sqlOf = (engine: string): string => (engine === OVER_LAKES ? 'duckdb' : engine)
/** A bind as the engine's SQL has it. */
export const bindIn = (engine: string, name: string): string =>
  (engine === 'postgres' ? `%(${name})s` : `${sqlOf(engine) === 'duckdb' ? '$' : ':'}${name}`)
