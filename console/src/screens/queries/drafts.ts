// SQL that was edited and is not saved yet, by its query. It is in the page's memory: there when
// its reader comes back from another screen, and gone with a reload, which the browser asks about
// first. No storage of the browser, no address and no tab's name holds a word of it.
import { computed, shallowReactive, watch } from 'vue'

export interface Draft {
  sql: string
  /** The query's latest revision when the edit began: a save says that it is made from it. */
  after: number
  /** The revision whose text it began as, and that text as the server has it. */
  from: number
  base: string
}
/** A new query that is not saved yet, as its form has it. */
export interface NewText {
  name: string
  engine: string
  description: string
  sql: string
}

const drafts = shallowReactive(new Map<string, Draft>())
/** By level: what was typed for a new query, until it is saved. */
export const newTexts = shallowReactive(new Map<string, NewText>())
/** By the query's id, which a rename leaves as it is. */
const keyOf = (level: string, id: string) => `${level} ${id}`

export const draftOf = (level: string, id: string): Draft | undefined => drafts.get(keyOf(level, id))
export function keepDraft(level: string, id: string, draft: Draft | null): void {
  if (draft) drafts.set(keyOf(level, id), draft)
  else drafts.delete(keyOf(level, id))
}

/** Whether a reload would lose something. */
const unsaved = computed(() => drafts.size > 0 || [...newTexts.values()].some(({ sql }) => sql.trim()))
const ask = (event: BeforeUnloadEvent) => { event.preventDefault() }
watch(unsaved, (now) => {
  if (now) window.addEventListener('beforeunload', ask)
  else window.removeEventListener('beforeunload', ask)
}, { flush: 'sync' })

/** For a test: a page that starts anew has none. */
export function forgetDrafts(): void {
  drafts.clear()
  newTexts.clear()
}
