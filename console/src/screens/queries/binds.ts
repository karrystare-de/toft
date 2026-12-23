// What a run's form has for each bind of its SQL: how the value is typed, and the value. It is in
// the page's memory until the page is left.
export const KINDS = [
  ['text', 'Text'], ['number', 'Number'], ['date', 'Date'], ['yes_no', 'True or false'], ['empty', 'Empty text'], ['null', 'Null'],
] as const
export type BindKind = (typeof KINDS)[number][0]
export interface Typed { kind: BindKind; value: string }

export const NOT_GIVEN = { message: 'No value is given', hint: 'Type one, or pick Empty text or Null.' }
/** What is missing: a field left as it was is no empty text. */
export const isGiven = ({ kind, value }: Typed): boolean => kind === 'empty' || kind === 'null' || value !== ''

/** A bind as the server reads it: a date goes as its text. */
export function sent(name: string, { kind, value }: Typed): { name: string; kind: string; value: string } {
  if (kind === 'empty') return { name, kind: 'text', value: '' }
  if (kind === 'null') return { name, kind: 'null', value: '' }
  return { name, kind: kind === 'date' ? 'text' : kind, value }
}
