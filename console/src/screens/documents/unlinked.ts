// Where other texts say a document's title in plain words (`docs.unlinked`): how many there are is on
// the tab of the panel, so they are looked for once as the page opens. Many texts may be read for it, so
// it is asked again only while the panel is open.
import { computed, shallowRef, watch } from 'vue'
import { get, inLevel } from '../../api'
import { useChanges } from '../../changes'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import type { Mentioned, PlainWords, Saying, Unlinked } from './shapes'

const OPEN = 60_000 // ms between two looks while the panel is open
const OLD = 30_000 // what is older is looked for again as it opens

interface Of {
  level: string; id: string
  /** What is looked for; nothing until that is known. */
  title: () => string | undefined
  isOpen: () => boolean
  /** Shows what else changed with a link: those of the document. */
  then: () => Promise<unknown>
}
export type UnlinkedOf = ReturnType<typeof useUnlinked>
export function useUnlinked({ level, id, title, isOpen, then }: Of) {
  const found = shallowRef<Unlinked | null>(null)
  let at = 0
  const { failure, now, plan } = usePoll<Unlinked | null>({
    ask: async (signal) => (title() ? await get<Unlinked>(inLevel(level, 'documents', id, 'unlinked'), {}, signal) : null),
    got: (answer) => {
      found.value = answer
      at = Date.now()
    },
    every: () => (isOpen() ? OPEN : null),
    key: title,
    own: 'failure',
  })
  watch(isOpen, (open) => {
    if (open && Date.now() - at > OLD) void now()
    else plan()
  })
  /** How many places there are, as far as was looked. */
  const count = computed(() => {
    const said = found.value
    if (!said || said.why) return undefined
    const places = said.documents.reduce((sum, one) => sum + one.places.length + one.more, 0)
    return said.more ? `${places}+` : places
  })
  const { changeOf, makingOf } = useChanges(() => level, async () => { await Promise.all([now(), then()]) })
  /** Make a link of one of the places of `text`. It is sent as it is when its turn comes: a link that was
   * made before it in the same text moved it. */
  const link = (text: Saying, place: PlainWords): Promise<boolean> => changeOf<Mentioned>(
    nameOf(text, place), ['documents', text.id, 'link_mention'],
    async () => ({ to: id, edit: text.edit, start: place.start, end: place.end }),
    (made) => {
      moveOn(text, made)
      return `Linked “${visible(place.words)}” in “${visible(text.title)}” (docs.link_mention).`
    },
  )
  return { found, failure, count, link, making: (text: Saying, place: PlainWords) => makingOf(nameOf(text, place)) }
}
const nameOf = (text: Saying, place: PlainWords): string => `${text.id} ${text.places.indexOf(place)}`

/** `text` once a link was made in it: what stands behind that is further on. */
export function moveOn(text: Saying, { edit, start, grew }: Mentioned): void {
  text.edit = edit
  for (const place of text.places) {
    if (place.start <= start) continue
    place.start += grew
    place.end += grew
  }
}
