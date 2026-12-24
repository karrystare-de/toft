// The headings of a text, where the section of one starts, which a `[[name#heading]]` opens, and the
// blocks of code in it. A text is read a line at a time, as it is typed again and again.

const FENCE = /^ {0,3}(`{3,}|~{3,})([^]*)$/
const HEADING = /^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/
const UNDERLINE = /^ {0,3}(=+|-+)[ \t]*$/
const LONGEST = 1000 // characters of a line that may be a heading

export interface Heading {
  /** Where it starts in the text, and where what is under it does. */
  at: number
  after: number
  level: number
  said: string
}
export interface Fence {
  at: number
  /** The end of its last line. */
  to: number
  /** The word it begins with: what the code is written in. */
  language: string
  /** Its lines; only of a `language` that was asked for. */
  text: string
  /** The headings it stands under end with this one. */
  under: string
}

/** The headings and the blocks of code of a text, in its order, by its lines without their ends. A
 * block that nothing closes is none. `wanted`: the language of which the code itself is given. */
export function* partsOf(lines: Iterable<string>, wanted?: string): Generator<Heading | Fence> {
  let at = 0
  let fence: { mark: string; at: number; language: string; lines: string[] } | null = null
  let above = { at: 0, text: '' }
  let under = ''
  for (const line of lines) {
    const start = at
    at += line.length + 1
    if (line.length > LONGEST) {
      if (fence?.language === wanted) fence?.lines.push(line)
      above = { at: start, text: '' }
      continue
    }
    const [, mark = '', rest = ''] = FENCE.exec(line) ?? []
    if (fence) {
      if (mark.startsWith(fence.mark) && !rest.trim()) {
        yield { at: fence.at, to: start + line.length, language: fence.language, text: fence.lines.join('\n'), under }
        fence = null
      } else if (fence.language === wanted) fence.lines.push(line)
      continue
    }
    if (mark && !(mark.startsWith('`') && rest.includes('`'))) {
      fence = { mark, at: start, language: rest.trim().split(/\s/, 1)[0]?.toLowerCase() ?? '', lines: [] }
      above = { at: start, text: '' }
      continue
    }
    const [, signs = '', said] = HEADING.exec(line) ?? []
    if (said !== undefined) yield { at: start, after: at, level: signs.length, said: (under = said) }
    const [, ruler = ''] = UNDERLINE.exec(line) ?? []
    if (above.text && ruler) yield { at: above.at, after: at, level: ruler.startsWith('=') ? 1 : 2, said: (under = above.text) }
    above = { at: start, text: said === undefined ? line.trim() : '' }
  }
}
export const isHeading = (part: Heading | Fence): part is Heading => 'said' in part

/** A heading by its words alone: a link needs none of the signs in it, and no capitals. */
export const wordsOf = (heading: string): string =>
  heading.normalize('NFC').replace(/[*_~`\\[\]#|^]/g, '').replace(/\s+/g, ' ').trim().toLowerCase()

/** Where the first section called `heading` starts; null when there is none. */
export function sectionAt(lines: Iterable<string>, heading: string): number | null {
  const wanted = wordsOf(heading)
  if (!wanted) return null
  for (const part of partsOf(lines)) {
    if (isHeading(part) && wordsOf(part.said) === wanted) return part.at
  }
  return null
}
