// What a run's form has for each bind of its SQL: how the value is typed, and the value
// (`given.ts` says what is kept of it).
export const KINDS = [
  ['text', 'Text'], ['number', 'Number'], ['date', 'Date'], ['yes_no', 'True or false'], ['empty', 'Empty text'], ['null', 'Null'],
] as const
export type BindKind = (typeof KINDS)[number][0]
export interface Typed { kind: BindKind; value: string }

export const NOT_GIVEN = { message: 'No value is given', hint: 'Type one, or pick Empty text or Null.' }
/** What is missing: a field left as it was is no empty text. */
export const isGiven = ({ kind, value }: Typed): boolean => kind === 'empty' || kind === 'null' || value !== ''

/** A bind as the server reads it: a date goes as its text. */
export interface Sent { name: string; kind: string; value: string }
export function sent(name: string, { kind, value }: Typed): Sent {
  if (kind === 'empty') return { name, kind: 'text', value: '' }
  if (kind === 'null') return { name, kind: 'null', value: '' }
  return { name, kind: kind === 'date' ? 'text' : kind, value }
}

/** The binds as the JSON that an operation's form takes, each the very value that the server read of
 * it (`_KINDS` in src/toft/console/screens/queries.py): a whole number has all its digits, and any
 * other is a float. `tests/binds.json` has what both must say. */
export const asJson = (binds: readonly Sent[]): string => `{${binds.map((one) => `${JSON.stringify(one.name)}:${jsonOf(one)}`).join(',')}}`
function jsonOf({ kind, value }: Sent): string {
  if (kind === 'text') return JSON.stringify(value)
  if (kind !== 'number') return kind === 'null' ? 'null' : value
  const typed = value.trim()
  if (/^[+-]?\d+$/.test(typed)) return String(BigInt(typed))
  const number = Number(typed.replaceAll('_', ''))
  const float = Object.is(number, -0) ? '-0' : String(number) // `String` leaves its sign out
  return /[.e]/.test(float) ? float : `${float}.0`
}
/** The same to read. */
export const saidOf = ({ kind, value }: Sent): string => (kind === 'null' ? 'null' : value === '' ? 'an empty text' : value)
