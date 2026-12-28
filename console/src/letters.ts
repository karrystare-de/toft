// Whether a letter that is pressed is one of a text that somebody types, though no field has it: the
// cursor is still on its way there, or its field went from under their hands. A page has letters of its
// own, as G and F, and none of them is heard then: `keys.ts` asks here before it runs one. No page has to
// remember this. One that sends its reader to a text that takes a while says so (`toText`).
//
// Three things tell. A text is on its way. The field that had the cursor is gone, and its reader did
// nothing to leave it. Or the letter came within a second of another one that was typed: what G has no
// use for is the first letter of a word, not a screen that somebody missed. All three are over as soon as
// the cursor is in a text, or the reader does something on purpose (`meant`): Esc, Tab, an arrow, a click,
// a key with Ctrl or Alt.
import { type Act, ACTS } from './acts'

const NEXT = 1000 // ms from one letter of a word to the next, for a slow hand
const COMES = 3000 // ms that a page may take, whose key into a text was pressed before it was there
/** The acts whose key leads to a text or a field, on the pages that have one. */
export const INTO_TEXT: readonly Act[] = ['intoText', 'rowsAndBack', 'rename', 'filter', 'add', 'addLink', 'tag']

let awaited: { by: Act; alone?: boolean } | null = null // the text on its way, and the key that leads there
let field: Element | null = null // where the cursor is, or was when nobody left it
let sent: Element | null = null // the one whose text was sent with Enter or saved, and which may close for that
let until = 0 // when what is typed is no part of the last word any more
let letterAt = -Infinity // when the last letter came that no field had
let keyAt = -Infinity // when the last key came that types nothing: an arrow, Home, one of the page's own

/** The reader is on the way to a text, by the key of `by` or as if by it: what is typed is for that, and
 * nothing hears it until the cursor is there. What this gives says that it does not come. `alone`: its
 * page puts the cursor there by itself, and nobody asked for that. */
export function toText(by: Act = 'intoText', alone = false): () => void {
  const mine = (awaited = { by, alone })
  until = Infinity
  return () => { if (awaited === mine) meant() }
}
/** Whether the reader waits for the text that the key of `by` leads to: a page that has it now puts the
 * cursor there. */
export const isTextAwaited = (by: Act): boolean => !!awaited && !awaited.alone && ACTS[awaited.by] === ACTS[by] && performance.now() < until
/** The text that was to take the cursor by itself does not. */
export function noText(): void { if (awaited?.alone) meant() }
/** The reader did something on purpose, which no text is typed with: the next letter is the page's. */
export function meant(): void {
  awaited = field = sent = null
  until = 0
  letterAt = -Infinity
}
/** How long ago the last letter came that no field had, in ms: a text that comes by itself waits until the
 * word is over, or the rest of it would be in there. */
export const sinceLetter = (): number => performance.now() - letterAt
/** When the reader last pressed a key that types nothing, by `performance.now()`: who goes on with the page by one
 * is not led back to where it opened. */
export const lastKey = (): number => keyAt
/** Whether a letter that no field has is typed all the same. */
export const isTyped = (): boolean => !!field || performance.now() < until

/** What takes every letter that is pressed in it: a field, a choice, an editor, the rows of a result. */
export const takesLetters = (at: EventTarget | null | undefined): at is HTMLElement => takesText(at) || at instanceof HTMLElement && !!at.closest('[role=grid]')
/** What somebody types in, letter by letter. */
const takesText = (at: EventTarget | null | undefined): at is HTMLElement =>
  at instanceof HTMLElement && (at.isContentEditable || !!at.closest('input:not([type=radio], [type=checkbox]), textarea, select, [contenteditable=true]'))

/** Both Ctrl and Alt with a sign are the AltGr that types it. */
const isChord = ({ key, ctrlKey, altKey, metaKey }: KeyboardEvent): boolean => metaKey || (ctrlKey !== altKey) || (ctrlKey && altKey && [...key].length > 1)
/** Whether text is typed with it: a letter, a sign, a space, Enter, a letter taken back. */
const isOfText = (event: KeyboardEvent): boolean => event.isComposing || /^(Process|Dead|Unidentified)$/.test(event.key)
  || !isChord(event) && ([...event.key].length === 1 || /^(Enter|Backspace|Delete)$/.test(event.key))
/** Whether it leaves a field: what it opens or closes is meant. */
const leaves = (event: KeyboardEvent): boolean => /^(Escape|Tab|F6)$/.test(event.key) || (event.altKey && isChord(event))
/** Whether it sends what is in the field `at`: Enter does where a text has one line. */
const sends = (event: KeyboardEvent, at: HTMLElement): boolean => event.key === 'Enter' && (isChord(event) || at.matches('input, select'))

/** A key was pressed, which `saves` or not: before anything hears it. */
export function typing(event: KeyboardEvent, saves: boolean): void {
  const at = event.composedPath()[0]
  const isIn = takesText(at)
  if (isIn && sends(event, at)) [awaited, field, sent] = [null, null, at]
  else if (isIn && isOfText(event)) [awaited, field, sent] = [null, at, null]
  else if (isOfText(event)) return
  else if (!isIn || leaves(event)) {
    keyAt = performance.now()
    return meant()
  } else if (saves) sent = at // a text in the page stays, one in a form may close
  until = isIn && isOfText(event) ? performance.now() + NEXT : 0
}
/** Nothing had it: a letter of no use, or one that is typed. A space, Enter or Del alone begins no word. */
export function unheard(event: KeyboardEvent): void {
  if (!isOfText(event) || (/^( |Enter|Backspace|Delete)$/.test(event.key) && !isTyped())) return
  if (!isTyped()) awaited = null // that was too long ago
  letterAt = performance.now()
  until = Math.max(until, performance.now() + NEXT)
}
/** Nor did the key of `by`, which leads to a text: its page may still be on its way. */
export function mayCome(by: Act): void {
  awaited = { by }
  until = performance.now() + COMES
}
/** The focus came to `at`; or a form that had it closed, and `at` has it now, which may be nothing. */
export function cameTo(at: EventTarget | null | undefined): void {
  if (takesLetters(at)) {
    meant()
    if (takesText(at)) field = at
  } else if (sent) { // it closes: who did not see that yet types on
    field = sent = null
    until = Math.max(until, performance.now() + NEXT)
  } else if (field) {
    const had = field
    // a form that closes gives the focus back while its field is still there
    queueMicrotask(() => { if (field === had && had.isConnected && !had.matches(':disabled')) field = null }) // it was left
  }
}
/** A click on `at`. */
export function clicked(at: EventTarget | undefined): void {
  const had = field
  meant()
  if (at instanceof Node && had?.contains(at)) field = had // it has the focus already, and no word of it comes
}
