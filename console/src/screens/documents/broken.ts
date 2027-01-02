// The links of a document's text that lead nowhere (`docs.broken_links`), and their fixes. A fix is the
// reader's own change, made by the editor: exactly in the place that the list shows, and only while the
// text is the one that the list was made from. Else nothing is put in, and the list is made anew.
import { computed, type Ref, shallowRef, watch } from 'vue'
import { get, inLevel } from '../../api'
import { useChanges, useOneAtATime } from '../../changes'
import type { Put } from '../../editor/files'
import type { Spot } from '../../editor/starts'
import { attempt, changed, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { changedSince, inPage } from '../../undos'
import type { Keeper } from './keeper'
import { makeNote } from './naming'
import { type Broken, type BrokenLinks, type Document, type Fix, TRASHES } from './shapes'

const OPEN = 60_000 // ms between two looks while the panel is open: what they name may come and go elsewhere
const OLD = 30_000 // as the panel is opened
const PAUSE = 1000 // after what was typed is kept: whoever types on is asked for once, and a long text rests longer

interface Of {
  level: string; id: string
  keeper: Readonly<Ref<Keeper | null>>
  document: Readonly<Ref<Document | null>>
  box: Readonly<Ref<{ swap: (spot: Spot, was: string, to: string) => Put | null; goToSpot: (spot: Spot) => void } | null>>
  isOpen: () => boolean
  /** Shows what else changed with a link: those of the document. */
  then: () => Promise<unknown>
}
export type BrokenOf = ReturnType<typeof useBroken>
export function useBroken({ level, id, keeper, document, box, isOpen, then }: Of) {
  const found = shallowRef<Pick<BrokenLinks, 'places' | 'more'> | null>(null)
  let of: string | null = null // the text that the places are in
  let asked: number | null = null // the edit of the text that was asked for last
  let isOther = false // the text is another one by now
  const { failure, now, plan } = usePoll<BrokenLinks | null>({
    async ask(signal) {
      asked = keeper.value?.edit() ?? null
      isOther = false
      return keeper.value ? await get<BrokenLinks>(inLevel(level, 'documents', id, 'broken_links'), {}, signal) : null
    },
    got(answer) {
      if (!answer || !keeper.value?.isAt(answer.edit)) return // of another text: it is asked for again once that is kept
      of = keeper.value.text()
      found.value = answer
    },
    every: () => (isOther ? PAUSE : isOpen() ? OPEN : null),
    key: () => !!keeper.value,
    own: 'failure',
  })
  const other = (): void => { isOther = true; plan() }
  watch(() => keeper.value?.state.keptAt, (at) => { if (at) other() })
  // the page looks at the document every few seconds, and most of the time it is the same one
  watch(() => document.value?.edit, (edit) => { if (edit !== asked) other() })
  watch(isOpen, (open) => { plan(open ? OLD : undefined) })
  const count = computed(() => {
    const { places, more } = found.value ?? { places: [], more: 0 }
    return places.length ? `${places.length + more} broken` : undefined
  })

  function fix(place: Broken, { link }: Fix): void {
    const put = of !== null && of === keeper.value?.text() ? box.value?.swap(place, place.link, link) : null
    if (!put) {
      void now()
      return tell('The text was changed since: nothing was put in.', { hint: 'The list shows it as it is now in a moment. Then press again.' })
    }
    of = /[`<]/.test(link) ? null : (keeper.value?.text() ?? null) // which may be the start of code for the next one
    if (found.value) found.value = without(found.value, place, link.length)
    changed(`Put ${visible(link)} in the place of ${visible(place.link)}.`, inPage(level, 'a broken link of a document was replaced', async () => {
      if (!put.out()) throw changedSince('that link was changed again, or its page was left')
    }))
  }
  const again = async (): Promise<void> => { await Promise.all([now(), then()]) }
  const { changeOf, makingOf } = useChanges(() => level, again)
  /** Whether what it names can be had back from the trash here. */
  const isRestorable = ({ why, of }: Broken): boolean => why === 'trash' && !!of && !!TRASHES[of.type] && (level === 'personal' || !of.id.startsWith('personal:'))
  const restore = ({ id: gone, type, name }: NonNullable<Broken['of']>) => changeOf(gone, [TRASHES[type] ?? '', gone, 'restore'], {},
    () => `“${visible(name)}” is back: the link leads there again (docs.${type === 'document' ? '' : 'library_'}restore).`)
  const { aloneOf, makingOf: makingNote } = useOneAtATime()
  /** Make the note that it would lead to. */
  const make = (title: string) => aloneOf(title, async () => {
    await attempt(async () => {
      const { said, undo } = await makeNote(level, title)
      changed(`${said}: the link leads there now (docs.new).`, { ...undo, back: (step) => undo.back(step).finally(again) })
    })
    await again()
  })
  const show = (place: Broken): void => box.value?.goToSpot(place)
  return { found, failure, count, fix, make, makingNote, isRestorable, restore, makingOf, show }
}

/** The places once `length` letters stand in the one of `place`: what is behind that on its line moved. */
export function without<Of extends Pick<BrokenLinks, 'places'>>(found: Of, place: Broken, length: number): Of {
  const grew = length - place.link.length
  const moved = (one: Broken) => (one.line === place.line && one.letter > place.letter ? { ...one, letter: one.letter + grew } : one)
  return { ...found, places: found.places.filter((one) => one !== place).map(moved) }
}
