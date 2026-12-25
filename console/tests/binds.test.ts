// What a value typed for a bind is for the server: `tests/unit/console/test_queries_screen.py` has the
// same table, read by the server's own rule.
import { expect, it } from 'vitest'
import { asJson, sent } from '../src/screens/queries/binds'

it.each([
  ['text', 'EU', '"EU"'], ['text', '42', '"42"'], ['text', 'a"b\n', '"a\\"b\\n"'], ['date', '2026-12-26', '"2026-12-26"'],
  ['number', '9007199254740993', '9007199254740993'], ['number', ' +5 ', '5'], ['number', '-007', '-7'],
  ['number', '0.1', '0.1'], ['number', '.5', '0.5'], ['number', '3.0', '3.0'], ['number', '1e3', '1000.0'], ['number', '1E-9', '1e-9'],
  ['yes_no', 'true', 'true'], ['yes_no', 'false', 'false'], ['null', '', 'null'], ['empty', '', '""'],
] as const)('a %s typed as %j goes as %s', (kind, typed, json) => {
  expect(asJson([sent('a', { kind, value: typed })])).toBe(`{"a":${json}}`)
})
