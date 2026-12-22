// Everything a run stores (a param, a log, a file's name) is another program's text. It is
// shown as text, and what a terminal or a browser would act on is shown as what it is.

const LINE = '\n'
const KEPT = new Set([LINE, '\t'])
// C1 controls, marks with no width, line separators, and the marks that turn text around
const HIDDEN =
  /[\u0080-\u009f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ufff9-\ufffb]/g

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

/** A param or a result's value on one line, or as indented JSON. */
export function shownValue(value: unknown): string {
  if (value === null || value === undefined) return '–'
  if (typeof value === 'string') return visible(value)
  return visible(typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value))
}

/** The name of the file at `path`, of any system. */
export const fileName = (path: string): string => path.split(/[\\/]/).at(-1) || path
