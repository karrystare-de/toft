// Cells on the clipboard, as Excel reads them: a table (HTML), which Excel takes first, and the same as
// text with tabs for every other program. In a text alone `=1+1` would be a formula, `007` a 7 and `1.5`
// a day in May where numbers have a comma. In the table each cell says what it is, in Office's own words:
// `mso-number-format`, `x:num`, `x:str` and `mso-data-placement`, as Excel writes them itself. The server
// makes the texts (`page_of` in src/toft/console/rows.py), and the patterns here follow it: `tests/cells.json`
// has a column of every type as it says them, for both sides' tests.
import type { GridColumn } from './components/DataGrid.vue'
import { visible } from './text'

/** The cells of one copy, and the characters in several: what is made and what the browser reads of it
 * anew take under a tenth of a second together. */
export const CELLS_MAX = 30_000
export const LETTERS_MAX = 5_000_000
const DIGITS = 15 // of a number that Excel keeps
const LETTERS = 32_767 // of a cell that it keeps

/** What Excel makes of some columns, by their names, that is not what is on the clipboard. */
export interface Noted {
  /** Numbers of more than 15 digits: Excel rounds them, so the column is text there. */
  asText: string[]
  /** The same of floating numbers, whose last digits are only how a computer writes them. */
  rounded: string[]
  /** Texts that are longer than one of its cells. */
  long: string[]
  /** Texts that a paste of the text alone would run. */
  formulas: string[]
}
export interface Clip extends Noted { text: string; html: string }

const NUMBER = /^-?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i
const SHORT = /^-?\d{1,11}$/ // Excel shows a longer one as 1.23457E+11 where no format says otherwise
const FLOAT = /^(half_?float|float|double)$|^(DOUBLE|FLOAT|REAL)$/
const digitsOf = (text: string) => text.replace(/e.*$/i, '').replace(/[-.]/g, '').replace(/^0+|0+$/g, '').length
const FORMULA = /^[\t\r\n]*[=@+-](?!$)/
const DAY = /^(?:19|[2-9]\d)\d\d-\d\d-\d\d$/
const MOMENT = /^(?:19|[2-9]\d)\d\d-\d\d-\d\d \d\d:\d\d:\d\d(\.\d{1,3})?$/ // it has no zones, and thousandths at the finest

const STYLE = `<style>${[
  ['.xt', '"\\@"'], ['.xi', '"0"'], ['.xd', '"yyyy\\-mm\\-dd"'], ['.xm', '"yyyy\\-mm\\-dd hh\\:mm\\:ss"'], ['.xf', '"yyyy\\-mm\\-dd hh\\:mm\\:ss\\.000"'],
].map(([name, format]) => `${name}{mso-number-format:${format}}`).join('')}br{mso-data-placement:same-cell}</style>`
const HEAD = `<html xmlns:x="urn:schemas-microsoft-com:office:excel"><head><meta charset="utf-8">${STYLE}</head><body><table>`
const FOLDS = /^\s|\s$|\s\s|[\t\n\r]/ // what HTML makes one space of, or nothing
const ACTS = /[&<>"]/
const NAMES: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }
const escaped = (text: string) => (ACTS.test(text) ? text.replace(/[&<>"]/g, (letter) => NAMES[letter] ?? letter) : text)
const asText = (text: string) => (FOLDS.test(text)
  ? `<td class=xt x:str="${escaped(text)}">${escaped(text).replace(/\r\n?|\n/g, '<br>').replace(/^ | (?= |$)/g, '&nbsp;')}</td>`
  : `<td class=xt>${escaped(text)}</td>`)
const asNumber = (text: string) => (SHORT.test(text) ? `<td>${text}</td>` : /^-?\d+$/.test(text) ? `<td class=xi>${text}</td>` : `<td x:num="${text}">${text}</td>`)
function asTime(text: string): string {
  if (DAY.test(text)) return `<td class=xd>${text}</td>`
  const [is, part] = MOMENT.exec(text) ?? []
  return is ? `<td class=${part ? 'xf' : 'xm'}>${text}</td>` : asText(text)
}
/** A cell of the text: in quotes where a tab or a line break in it would end it. */
const QUOTED = /[\t\n\r]|^"/
const field = (text: string) => (QUOTED.test(text) ? `"${text.replace(/"/g, '""')}"` : text)

/** `rows` of whole texts as both; `named`: under the names of their columns. A null is an empty cell, as
 * an empty text is: the clipboard has no other word for it. */
export function clipOf(columns: readonly GridColumn[], rows: readonly (readonly (string | null)[])[], named: boolean): Clip {
  const noted: Noted = { asText: [], rounded: [], long: [], formulas: [] }
  const any = (at: number, is: (text: string) => boolean): boolean => {
    for (const row of rows) { const text = row[at]; if (text && is(text)) return true }
    return false
  }
  const makes = columns.map(({ name, type, kind }, at) => {
    if (kind === 'time') return asTime
    if (kind === 'number') {
      const number = (text: string) => (NUMBER.test(text) ? asNumber(text) : asText(text))
      if (!any(at, (text) => text.length > DIGITS && NUMBER.test(text) && digitsOf(text) > DIGITS)) return number
      const isFloat = FLOAT.test(type)
      noted[isFloat ? 'rounded' : 'asText'].push(name)
      return isFloat ? number : asText
    }
    if (any(at, (text) => text.length > LETTERS)) noted.long.push(name)
    if (any(at, (text) => FORMULA.test(text) && !NUMBER.test(text))) noted.formulas.push(name)
    return asText
  })
  const lines: string[] = []
  let html = HEAD
  if (named) {
    lines.push(columns.map(({ name }) => field(name)).join('\t'))
    html += `<tr>${columns.map(({ name }) => asText(name)).join('')}</tr>`
  }
  for (const row of rows) {
    let line = ''
    html += '<tr>'
    for (let at = 0; at < makes.length; at += 1) {
      const text = row[at] ?? null
      if (at) line += '\t'
      if (text === null) html += '<td></td>'
      else {
        line += field(text)
        html += makes[at]?.(text) ?? ''
      }
    }
    html += '</tr>'
    lines.push(line)
  }
  // one cell by itself is its value: it goes into a query or a message, with no quotes of a table
  const alone = !named && rows.length === 1 && columns.length === 1
  return { ...noted, text: alone ? rows[0]?.[0] ?? '' : lines.join('\r\n'), html: `${html}</table></body></html>` }
}

const some = (names: readonly string[]): string => {
  const [last = '', ...others] = names.slice(0, 3).map(visible).reverse()
  if (names.length > 3) return `${others.reverse().join(', ')}, ${last} and ${names.length - 3} more`
  return others.length ? `${others.reverse().join(', ')} and ${last}` : last
}
/** What a reader must know of a copy before it is pasted into Excel, or null. */
export function notedOf({ asText, rounded, long, formulas }: Noted): string | null {
  const of = (names: string[], has: string, one: string, more = one) => (names.length ? [`${some(names)} ${names.length === 1 ? 'has' : 'have'} ${has}: ${names.length === 1 ? one : more}.`] : [])
  return [
    ...of(asText, 'numbers of more than 15 digits, which Excel would round', 'the column arrives as text', 'the columns arrive as text'),
    ...of(rounded, 'numbers of more than 15 digits', 'Excel rounds them'),
    ...of(long, `a text of more than ${LETTERS.toLocaleString('en')} characters`, 'Excel cuts it there'),
    ...of(formulas, 'text that begins like a formula', 'paste it with Ctrl+V, as “text only” would have Excel compute it'),
  ].join(' ') || null
}
