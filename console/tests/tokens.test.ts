// The page splits SQL as the server does (`toft.core.sql_text`). `sqltokens.json` has random texts
// with the parts the server sees in each (tests/unit/core/test_sql_text.py writes it).
import { expect, it } from 'vitest'
import { tokensOf } from '../src/editor/tokens'
import texts from './sqltokens.json'

it('splits a text as the server does, on every engine', () => {
  const engines = new Set<string>()
  for (const [engine, text, parts] of texts as [string, string, string][]) {
    engines.add(engine)
    const said = tokensOf(text, engine).map(({ kind, from, to }) => `${kind.slice(0, 1)}${from}-${to}`).join(' ')
    expect(said, `${engine} ${JSON.stringify(text)}`).toBe(parts)
  }
  expect([...engines].sort()).toEqual(['duckdb', 'oracle', 'postgres', 'sqlite'])
})
