// Opens an editor for a page that needs one. It is loaded with the first of them, so that no other
// page waits for it.
import { notLoaded } from '../api'
import { fromConsole } from '../recognise'
import type { Editor, Opening } from './editor'

/** What a page says when the editor holds not all that it shows (`Opening.untaken`). */
export const UNTAKEN = 'The editor did not take what you typed last: copy it, and reload the page'

/** Null when `opening` has nothing to open by the time the editor is there: its page was left. */
export async function openWhenLoaded(opening: () => Opening | null): Promise<Editor | null> {
  try {
    const { openEditor } = await fromConsole(() => import('./editor'))
    const now = opening()
    return now && openEditor(now)
  } catch (error) {
    throw await notLoaded('the editor, which shows the text,', error, { code: 'EDITOR_NOT_LOADED', hint: 'Reload the page.' })
  }
}
