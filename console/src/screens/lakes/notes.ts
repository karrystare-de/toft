// The note of a table while it is edited: in the page's memory, there when its reader comes back
// from another screen.
import { shallowReactive } from 'vue'
import { askBeforeLosing } from '../../unsaved'

export interface Draft {
  text: string
  /** The note it was made from: a save says that it takes the place of this one. */
  was: string
}
const drafts = shallowReactive(new Map<string, Draft>())
const keyOf = (level: string, table: string) => `${level} ${table}`
export const draftOf = (level: string, table: string): Draft | undefined => drafts.get(keyOf(level, table))
export function keepDraft(level: string, table: string, draft: Draft | null): void {
  if (draft) drafts.set(keyOf(level, table), draft)
  else drafts.delete(keyOf(level, table))
}
askBeforeLosing(() => [...drafts.values()].some(({ text, was }) => text.trim() !== was))
/** For a test: a page that starts anew has none. */
export const forgetNotes = (): void => drafts.clear()
