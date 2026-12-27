// What a `[[` in the text of a document may go on with, and the note that is made when nothing is called
// so: it waits in the level's Inbox, and the page stays where it is. Its one Undo takes the note and the
// link to it away.
import { Failure, inLevel, post } from '../../api'
import type { Naming, Offered } from '../../editor/linknames'
import { attempt, changed } from '../../notices'
import { inWords, visible } from '../../text'
import type { Told } from '../../undos'
import { inboxOf } from '../inbox/capturing'
import { unmake } from './changes'
import type { Linkable } from './shapes'

/** Of the document `id` of `level`, whose text is written. */
export function namingFor(level: string, id: string): Naming {
  return {
    async find(text, shown, signal): Promise<Offered> {
      const { names, new: title } = await post<Linkable>(inLevel(level, 'documents', id, 'linkable'), { text, shown }, { signal })
      return {
        names: names.map(({ name, kind, type, status, link }) => ({
          name: visible(name), sign: [inWords(kind ?? type), status === 'active' ? '' : inWords(status)].filter(Boolean).join(' · '), link,
        })),
        new: title,
      }
    },
    async make(title, link) {
      await attempt(async () => {
        const made = await post<{ id: string; title: string } & Told>(inLevel(level, 'documents', 'new'), { title, kind: 'note', unsorted: true })
        const undo = unmake(made, level, made.id)
        changed(`Made the note “${made.title}” in ${inboxOf(level)}, and linked it (docs.new).`, { ...undo, async back(step) {
          if (!link.out()) {
            throw new Failure({
              code: 'TEXT_CHANGED', over: true, message: 'Nothing was undone: the link to it was changed since, or the page with it is closed',
              hint: 'Take the link out of the text, and delete the note on its page.',
            })
          }
          try {
            return await undo.back(step)
          } catch (error) {
            link.again()
            throw error
          }
        } })
      })
    },
  }
}
