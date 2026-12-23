// Where a section of a text starts, by its heading: what a `[[name#heading]]` opens.
import type { Text } from '@codemirror/state'

const FENCE = /^ {0,3}(`{3,}|~{3,})([^]*)$/
const HEADING = /^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/
const UNDERLINE = /^ {0,3}(?:=+|-+)[ \t]*$/
const LONGEST = 1000 // characters of a line that may be a heading

/** A heading by its words alone: a link needs none of the signs in it, and no capitals. */
const wordsOf = (heading: string): string =>
  heading.normalize('NFC').replace(/[*_~`\\[\]#|^]/g, '').replace(/\s+/g, ' ').trim().toLowerCase()

/** Where the first section called `heading` starts; null when there is none. */
export function sectionAt(doc: Text, heading: string): number | null {
  const wanted = wordsOf(heading)
  if (!wanted) return null
  let at = 0
  let fence = ''
  let above = { at: 0, text: '' }
  for (const line of doc.iterLines()) {
    const start = at
    at += line.length + 1
    if (line.length > LONGEST) {
      above = { at: start, text: '' }
      continue
    }
    const [, mark = '', rest = ''] = FENCE.exec(line) ?? []
    if (fence) {
      if (mark.startsWith(fence) && !rest.trim()) fence = ''
      continue
    }
    if (mark && !(mark.startsWith('`') && rest.includes('`'))) fence = mark
    const said = HEADING.exec(line)?.[1]
    if (said !== undefined && wordsOf(said) === wanted) return start
    if (above.text && UNDERLINE.test(line) && wordsOf(above.text) === wanted) return above.at
    above = { at: start, text: said === undefined && !fence ? line.trim() : '' }
  }
  return null
}
