// What a page of a document opens with, from the page before it: the cursor in the text of one
// that was just made, or at the section a link names. What is typed before it is there is no key of the
// page. It is kept in the page's memory for that one time, and never in the address: a heading is a part
// of a document's text.
import { toText } from '../../letters'

let made: string | null = null
export function madeNow(id: string): void {
  made = id
  toText()
}
export function wasMadeNow(id: string): boolean {
  const is = made === id
  if (is) made = null
  return is
}

let section: { id: string; heading: string } | null = null
export function openAt(id: string, heading: string): void {
  section = { id, heading }
  toText()
}
/** The heading its page is to open at; null for its start, or where the reader was. */
export function openedAt(id: string): string | null {
  const heading = section?.id === id ? section.heading : null
  section = null
  return heading
}
