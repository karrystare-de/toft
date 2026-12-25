// What a value typed for a bind goes as in "Save all rows": the kind that is picked, what is typed, and its
// JSON. The server's test reads the same table by the server's own rule (test_queries_screen.py), so the
// run and the save have the same values.
import { expect, it } from 'vitest'
import { asJson, type BindKind, sent } from '../src/screens/queries/binds'
import TYPED from './binds.json'

it.each(TYPED as [BindKind, string, string][])('a %s typed as %j goes as %s', (kind, typed, json) => {
  expect(asJson([sent('a', { kind, value: typed })])).toBe(`{"a":${json}}`)
})
