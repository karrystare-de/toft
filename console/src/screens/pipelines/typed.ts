// A value that is typed for a variable, in the words that the server reads back as that value. It takes
// a value for JSON when each number in it stands as Python writes that number (`2.5`, `1e-05`), and for
// a text otherwise, as `3.10` may be a version. The page knows which variables are numbers.
import type { Variable } from './shapes'

/** What the document holds in a variable, or in every place of a bind; `any`: no value, or values of more kinds. */
export type Kind = 'text' | 'number' | 'yes' | 'list' | 'any'
/** What goes with the call, or what is wrong with what was typed. */
export type Word = { word: string } | { message: string; hint: string }

const NUMBER = /^(-?)(0|[1-9]\d*)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/ // as JSON has them
const EMPTY = ["''", '""'] // how an empty text is typed in a field: one left empty gives nothing
const NO_VALUE = 'null'

export function kindOf(lines: readonly Variable[]): Kind {
  const known = lines.flatMap(({ value, is_text: text }) => (value === null ? [] : [{ value, text }]))
  const all = (is: (one: { value: string; text: boolean }) => boolean) => known.length > 0 && known.every(is)
  if (all(({ text }) => text)) return 'text'
  if (lines.some(({ kind }) => kind === 'list')) return 'list'
  if (all(({ value, text }) => !text && NUMBER.test(value))) return 'number'
  return all(({ value, text }) => !text && ['true', 'false'].includes(value)) ? 'yes' : 'any'
}
export function wordOf(kind: Kind, typed: string): Word {
  const value = typed.trim()
  if (kind === 'text' || kind === 'any') {
    if (EMPTY.includes(value)) return { word: '""' }
    return { word: kind === 'text' ? JSON.stringify(typed) : typed }
  }
  if (value === NO_VALUE) return { word: value }
  if (kind === 'number') return numberOf(value)
  if (kind === 'list') return listOf(value)
  return ['true', 'false'].includes(value) ? { word: value } : { message: 'This is true or false in the document', hint: 'Pick one, or leave it for the document’s own' }
}

const TYPE_ONE = 'Type one, such as 12, -2.5 or 1e3, or null for no value'
function numberOf(typed: string): Word {
  const [, sign, whole = '', part, power] = NUMBER.exec(typed) ?? []
  if (!whole) return { message: 'This is a number in the document', hint: TYPE_ONE }
  if (part === undefined && power === undefined) return { word: whole === '0' ? whole : typed } // as many digits as it has
  const number = Number(typed)
  const as = asPython(number)
  if (!Number.isFinite(number) || (number === 0 && /[1-9]/.test(whole + (part ?? '')))) return { message: 'This is out of the range of a number', hint: TYPE_ONE }
  const wholly = Number.isInteger(number) && !as.includes('e')
  if (exactly(typed) !== exactly(as)) return { message: `With so many digits it would become ${wholly ? `${as}.0` : as}`, hint: 'Type that, or fewer digits' }
  return { word: wholly && power === undefined ? `${sign && number ? sign : ''}${as.replace('-', '')}.0` : as }
}
/** The digits of a decimal and the power of ten of the last: the same of two that are the same number. */
function exactly(decimal: string): string {
  const [, sign, whole = '', part = '', power = '0'] = NUMBER.exec(decimal) ?? []
  const digits = (whole + part).replace(/^0+/, '')
  const short = digits.replace(/0+$/, '')
  return short ? `${sign ?? ''}${short}e${Number(power) - part.length + digits.length - short.length}` : '0'
}
/** A number as Python writes it, but for the `.0` of a whole one: the same digits as the browser's,
 * which writes a small and a large one in another way. */
function asPython(number: number): string {
  const [digits = '', power = '0'] = number.toExponential().split('e')
  const by = Number(power)
  return by >= -4 && by < 16 ? String(number) : `${digits}e${by < 0 ? '-' : '+'}${String(Math.abs(by)).padStart(2, '0')}`
}

/** A list as JSON has it, each number in it as it is sent alone; what stands in quotes stays. */
function listOf(typed: string): Word {
  const wrong: Word[] = []
  const word = typed.replace(/"(?:[^"\\]|\\.)*"|-?\d[\w.+-]*/g, (one) => {
    if (one.startsWith('"')) return one
    const number = numberOf(one)
    if ('word' in number) return number.word
    wrong.push(number)
    return one
  })
  const none = { message: 'This is a list in the document', hint: 'Type it as [1, 2] or ["a", "b"]' }
  try {
    if (!Array.isArray(JSON.parse(typed))) return none
  } catch {
    return none
  }
  return wrong[0] ?? { word }
}
