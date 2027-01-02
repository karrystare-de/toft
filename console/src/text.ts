// Everything a run stores (a param, a log, a file's name) is another program's text. It is
// shown as text, and what a terminal or a browser would act on is shown as what it is.

const LINE = '\n'
const KEPT = new Set([LINE, '\t'])
// C1 controls, marks with no width, line separators, the marks that turn text around, and the
// letters and symbols that show nothing (the server's `toft.core.descriptions.shows` knows them)
const HIDDEN =
  /[\u0080-\u009f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u2028-\u202e\u2060-\u206f\u2800\u3164\ufeff\uffa0\ufff9-\ufffb]/g

/** `T` when its source says all of it, and `never` when something is put into it as the page runs, which may be a name:
 * for a function that takes only a text of its own page (`text: T & Whole<T>`). */
export type Whole<T extends string> = T extends unknown ? (Record<never, never> extends Record<T, 1> ? never : T) : never

/** `text` with nothing in it that acts: control characters show as `^[` (a terminal code's
 * start), `^G`, as `cat -v` has them, and hidden marks by their number. A progress bar's `\r` starts a line, as each of its states was one. */
export function visible(text: string): string {
  return text
    .replace(/\r\n?/g, LINE)
    .replace(/[\0-\x1f\x7f]/g, (c) => {
      return KEPT.has(c) ? c : `^${String.fromCharCode(c.charCodeAt(0) ^ 0x40)}`
    })
    .replace(HIDDEN, (c) => `⟨${c.charCodeAt(0).toString(16).toUpperCase().padStart(4, '0')}⟩`)
}

/** A count, as every page writes one: `1,675`. */
export const number = (n: number): string => n.toLocaleString('en')
/** A count with what is counted: `1,675 tasks`. */
export const many = (n: number, one: string, more = `${one}s`): string => `${number(n)} ${n === 1 ? one : more}`

/** The name of a stage, as words: `in_use` is what a command takes. */
export const inWords = (name: string): string => visible(name).replaceAll('_', ' ')

/** A param or a result's value on one line, or as indented JSON. */
export function shownValue(value: unknown): string {
  if (value === null || value === undefined) return '–'
  if (typeof value === 'string') return visible(value)
  return visible(typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value))
}

/** What a form's field holds, in a line of a sentence: the start of it, when it is long. */
export function saidOf(value: unknown): string {
  const text = value === true ? 'on' : Array.isArray(value) ? value.join(', ') : typeof value === 'string' ? value : JSON.stringify(value)
  return text.length > 60 ? `${text.slice(0, 60)}…` : text
}

/** The name of the file at `path`, of any system. */
export const fileName = (path: string): string => path.split(/[\\/]/).at(-1) || path
