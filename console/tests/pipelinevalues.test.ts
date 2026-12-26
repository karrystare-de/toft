// What is typed for a variable of a pipeline, as `pipeline.run` takes it. It reads a value as JSON when
// each number in it is written as Python writes that number, and takes any other for a text: so a
// number goes as Python writes it, and one that would lose a digit does not go.
import { expect, it } from 'vitest'
import { formOf, varsOf, wrongIn } from '../src/screens/pipelines/given'
import type { Pipeline, Variable } from '../src/screens/pipelines/shapes'

const line = (value: string | null, more: Partial<Variable> = {}): Variable => ({ name: 'v', kind: 'scalar', required: value === null, value, is_text: false, ...more })
const of = (...variables: Variable[]) => ({ variables }) as Pipeline
const [NUMBER, TEXT, YES, LIST, ANY] = [line('1'), line('a', { is_text: true }), line('true'), line('["a"]', { kind: 'list' }), line(null)]
/** What goes with the call for what is typed, or what is said of it at the field. */
const sent = (typed: string, ...variables: Variable[]): string => {
  const given = { ':v': typed }
  const [wrong] = wrongIn(of(...variables), given)
  expect(wrong?.field ?? ':v').toBe(':v')
  return wrong ? `${wrong.message}. ${wrong.hint ?? ''}` : varsOf(of(...variables), given).vars?.join() ?? ''
}
const NONE = 'This is a number in the document. Type one, such as 12, -2.5 or 1e3, or null for no value'

it('a number goes as the number it is, in the words that it is read back from', () => {
  const said = Object.fromEntries([
    '12', ' 12 ', '-3', '-0', '0', '2.5', '2.50', '2.0', '2.00', '0.0', '-0.0', '1e3', '1E3', '1.5e3', '-1e+3', '25e-1', '1e-7', '0.00001', '0.0001', '1e15', '1e16', '1e22', '1.25e300', '0.1',
    '987654321098765432109876543210', '9007199254740993', '1234567890.123', 'null',
  ].map((typed) => [typed, sent(typed, NUMBER).replace('v=', '')]))
  expect(said).toEqual({
    '12': '12', ' 12 ': '12', '-3': '-3', '-0': '0', '0': '0', '2.5': '2.5', '2.50': '2.5', '2.0': '2.0', '2.00': '2.0', '0.0': '0.0', '-0.0': '0.0', '1e3': '1000', '1E3': '1000', '1.5e3': '1500',
    '-1e+3': '-1000', '25e-1': '2.5', '1e-7': '1e-07', '0.00001': '1e-05', '0.0001': '0.0001', '1e15': '1000000000000000', '1e16': '1e+16', '1e22': '1e+22', '1.25e300': '1.25e+300', '0.1': '0.1',
    '987654321098765432109876543210': '987654321098765432109876543210', '9007199254740993': '9007199254740993', '1234567890.123': '1234567890.123', null: 'null',
  })
})
it('what is no number is refused at the field, and so is one that would lose a digit', () => {
  for (const typed of ['ten', '1.2.3', '1-2', '2026-12-20', '007', '12.', '.5', '+5', '1,5', '1e', '0x10', 'NaN', 'Infinity', '1 2', "''", 'true', '[1]']) expect(sent(typed, NUMBER), typed).toBe(NONE)
  expect(sent('0.12345678901234567890', NUMBER)).toBe('With so many digits it would become 0.12345678901234568. Type that, or fewer digits')
  expect(sent('9007199254740993.5', NUMBER)).toContain('it would become 9007199254740994.0')
  for (const typed of ['1e400', '-1e400', '1e-400']) expect(sent(typed, NUMBER), typed).toBe('This is out of the range of a number. Type one, such as 12, -2.5 or 1e3, or null for no value')
})
it('true and false are those alone, also where another revision had a text', () => {
  expect(['true', 'false', 'null', 'maybe', 'True', '1'].map((typed) => sent(typed, YES))).toEqual([
    'v=true', 'v=false', 'v=null', ...Array.from({ length: 3 }, () => 'This is true or false in the document. Pick one, or leave it for the document’s own'),
  ])
})
it('a text stays one, whatever it reads as', () => {
  expect(['12', 'null', '1e3', '[1]', ' a ', 'a"b\\', "''", '""', 'x\ny'].map((typed) => sent(typed, TEXT))).toEqual([
    'v="12"', 'v="null"', 'v="1e3"', 'v="[1]"', 'v=" a "', 'v="a\\"b\\\\"', 'v=""', 'v=""', 'v="x\\ny"',
  ])
})
it('a date word goes as the text it is, also blanks and all, and the field of a day names the words', () => {
  const day = line('@yesterday', { is_text: true, is_date: true })
  expect(['@today-7', ' @Today - 7 ', '2026-12-20'].map((typed) => sent(typed, day))).toEqual(['v="@today-7"', 'v=" @Today - 7 "', 'v="2026-12-20"'])
  expect(sent('["@yesterday", "2026-12-20"]', LIST)).toBe('v=["@yesterday", "2026-12-20"]')
  const helps = [day, TEXT, NUMBER, ANY].map((one) => formOf(of(one), false, '').fields[0]?.help ?? '')
  expect(helps[0]).toBe('A day, such as 2026-12-20, or a date word: @today, @yesterday, @today-7 (any number of days), @month (its first day) or @last-month.')
  expect(helps.slice(1, 3).join()).not.toContain('@')
  expect(helps[3]).toContain('@yesterday and the other date words are days')
  const days = line('["2026-12-20"]', { kind: 'list', is_date: true })
  expect(formOf(of(days), false, '').fields[0]?.help).toBe('A list of days or date words: ["2026-12-20", "@yesterday"].')
})
it('a list goes as one, with its numbers as the numbers they are', () => {
  expect(['["a", "2.50"]', '[1, 2.50, 1e3]', '[]', 'null', '["a\\"1.0,", 0.10]'].map((typed) => sent(typed, LIST))).toEqual([
    'v=["a", "2.50"]', 'v=[1, 2.5, 1000]', 'v=[]', 'v=null', 'v=["a\\"1.0,", 0.1]',
  ])
  for (const typed of ['a', '12', '[1', '[1, 007]', "['a']", '{"a": 1}', "''"]) expect(sent(typed, LIST), typed).toBe('This is a list in the document. Type it as [1, 2] or ["a", "b"]')
  expect(sent('[0.12345678901234567890]', LIST)).toContain('it would become 0.12345678901234568')
})
it('one that a slice cuts may be given, and need not be', () => {
  const [ids, top] = [line(null, { kind: 'list', required: false }), line(null, { required: false })]
  expect([wrongIn(of(ids), {}), wrongIn(of(top), {}), varsOf(of(ids, top), {})]).toEqual([[], [], {}])
  expect(['[1, 2.50]', '["a"]', '[]'].map((typed) => sent(typed, ids))).toEqual(['v=[1, 2.5]', 'v=["a"]', 'v=[]'])
  expect(sent('1', ids)).toBe('This is a list in the document. Type it as [1, 2] or ["a", "b"]')
  expect(['12', '2026-12-20'].map((typed) => sent(typed, top))).toEqual(['v=12', 'v=2026-12-20'])
})
it('one that the document has no value for, or values of more kinds, goes as the command line takes it', () => {
  expect(['2026-12-20', '12', '2.50', '"12"', 'true', "''"].map((typed) => sent(typed, ANY))).toEqual(['v=2026-12-20', 'v=12', 'v=2.50', 'v="12"', 'v=true', 'v=""'])
  // a bind that two steps give other values
  expect(sent('x', line('1', { kind: 'bind' }), line('a', { kind: 'bind', is_text: true }))).toBe('v=x')
  expect(sent('x', line('1', { kind: 'bind' }), line('2', { kind: 'bind' }))).toBe(NONE)
  const [one, none] = [line('a', { kind: 'bind', is_text: true }), line(null, { kind: 'bind' })]
  expect(sent('1', one, none)).toBe('v="1"')
  expect([wrongIn(of(one, none), {}), wrongIn(of(none, one), {}, false), wrongIn(of(one), {})].map((found) => found.length)).toEqual([1, 0, 0]) // the second step gives none
})
