// What a page of a document opens with, from the page before it: the cursor in the text of one
// that was just made, or at the section a link names. It is kept in the page's memory for that
// one time, and never in the address: a heading is a part of a document's text.
let made: string | null = null
export const madeNow = (id: string): void => { made = id }
export function wasMadeNow(id: string): boolean {
  const is = made === id
  if (is) made = null
  return is
}

let section: { id: string; heading: string } | null = null
export const openAt = (id: string, heading: string): void => { section = { id, heading } }
/** The heading its page is to open at; null for its start, or where the reader was. */
export function openedAt(id: string): string | null {
  const heading = section?.id === id ? section.heading : null
  section = null
  return heading
}
