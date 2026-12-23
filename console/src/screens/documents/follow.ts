// Following a `[[link]]` of a document's text: to the artifact it names, a document at the section
// it names.
import { onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { inLevel, post } from '../../api'
import { attempt, tell } from '../../notices'
import { openIn } from '../artifacts/address'
import { openAt } from './fresh'
import type { Named } from './shapes'

interface Page {
  level: () => string
  id: () => string
  /** Show a section of this document itself, or its start. */
  goTo: (heading: string | null) => void
}
export function useFollow({ level, id, goTo }: Page) {
  const router = useRouter()
  let left = false
  onBeforeUnmount(() => { left = true })
  /** Follow the link that has `target` between its brackets; null when the cursor is in none. */
  return async (target: string | null): Promise<void> => {
    if (target === null) return tell('The cursor is in no [[link]].', { hint: 'Put it in one, and press Ctrl+Enter again.' })
    const from = { level: level(), id: id() }
    let named: Named | null = null
    const said = await attempt(async () => {
      ({ names: named } = await post<{ names: Named | null }>(inLevel(from.level, 'documents', from.id, 'follow'), { target }))
    })
    if (!said || left) return
    const to = named as Named | null
    if (!to) return tell('Nothing has that name here.', { hint: 'It is a link once something is called that. Ctrl+K finds what there is.' })
    if (to.id === from.id) return goTo(to.heading)
    if (to.heading && to.type === 'document') openAt(to.id, to.heading)
    await router.push(openIn(from.level, to))
  }
}
