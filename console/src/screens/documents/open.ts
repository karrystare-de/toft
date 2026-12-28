// A document that a page has open: what it is now, and its text, which a keeper has (`keeper.ts`).
// A text that was written elsewhere takes its place while nothing typed here waits, and the page
// says so.
import { computed, onBeforeUnmount, shallowRef, watch } from 'vue'
import { get, inLevel } from '../../api'
import { isTextAwaited, meant, toText } from '../../letters'
import { labelOf, notActive } from '../../levels'
import { tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useVisit } from '../artifacts/visit'
import { useComing } from './fresh'
import { findKeeper, type Keeper, keepText } from './keeper'
import { type Document, titleOf } from './shapes'
import { useDocumentWords } from './words'

interface Opening {
  level: string
  id: string
  /** Whether the text that comes now, the document's `edit`, is of a change made on this page. */
  isMine: (edit?: number) => boolean
  /** Whether lines were carried over on this page, or taken out, after the document's `edit`. */
  hasCarried?: (edit: number) => boolean
}
/** The pages that have a document open. One may be open twice, and both show one text (`keeper.ts`). */
const openings = new Set<Opening>()
export function useDocument(opening: Opening) {
  const { level, id } = opening
  const ofIt = () => [...openings].filter((one) => one.level === level && one.id === id)
  const isMine = (edit?: number) => ofIt().some((one) => one.isMine(edit))
  const hasCarried = (edit: number) => ofIt().some((one) => one.hasCarried?.(edit))
  /** Of what both would say, one does. */
  const says = () => ofIt()[0] === opening
  openings.add(opening)
  const words = useDocumentWords(level)
  /** What it is now, but for its text: that is the keeper's. */
  const document = shallowRef<Document | null>(null)
  const keeper = shallowRef<Keeper | null>(null)
  function take(its: Keeper | null): void {
    keeper.value?.leave(opening)
    its?.stay(opening)
    keeper.value = its
  }
  /** A text a page was left with, and that is not kept yet, is there before any answer, as is the one of
   * another page that has it open. */
  take(findKeeper(level, id) ?? null)
  const its = () => (keeper.value?.id === id && !keeper.value.ended() ? keeper.value : null)
  const { failure, now } = usePoll<Document>({
    ask: (signal) => get(inLevel(level, 'documents', id), { unless_edit: its()?.edit() }, signal),
    got(answer) {
      document.value = { ...answer, text: null }
      if (!its()) take(findKeeper(level, id) ?? keepText({ level, document: answer, versionAfter: () => words.value.settings.version_after_s }))
      const text = keeper.value
      // who only reads here just gets the text
      if (!text?.seen(answer) || isMine(answer.edit) || text.state.keptAt === null) return
      text.state.elsewhere = true
      tell(`“${answer.title}” was changed elsewhere: this is its text now.`, { hint: 'Its versions show what changed.' })
    },
    every: () => 5000,
    own: 'failure',
  })
  onBeforeUnmount(() => {
    openings.delete(opening)
    keeper.value?.leave(opening)
  })
  // on the other side its text was let go, or goes on as another document's: this one has the document's again
  watch(() => keeper.value?.state.ended, (over) => { if (over) void letGo() }, { flush: 'sync' })
  watch(() => keeper.value?.state.id, (now_, was) => { if (now_ && was && now_ !== id) void now() })
  watch(() => keeper.value?.state.keptAt, () => { if (keeper.value) keeper.value.state.elsewhere = false })
  watch(() => keeper.value?.state.renames, (now, was) => {
    if (!now || was === undefined || !says() || isMine() || keeper.value?.state.keptAt === null) return
    tell('Something this document links to has another title now: its links say that one.', { hint: 'Its versions show what changed.' })
  }, { flush: 'sync' })

  watch(() => keeper.value?.state.carries, (now) => {
    if (!now || !says() || isMine() || hasCarried(keeper.value?.state.carriesSince ?? 0)) return
    tell('A line was carried over into this text, taken out of it or ticked, or a name in it was made a link, elsewhere: what you typed has that too.', { hint: 'Its versions show what changed.' })
  }, { flush: 'sync' })

  async function letGo(): Promise<void> {
    take(null)
    await now()
  }
  const visit = useVisit(level, () => document.value?.id)

  const personal = computed(() => level !== 'personal' && document.value?.level === 'personal')
  const trashed = computed(() => document.value?.status === 'trashed')
  /** Why nothing of it can be changed here. */
  const fixed = computed(() => {
    const name = visible(labelOf(level))
    if (personal.value) return `Personal’s is read-only in ${name}: open it in Personal`
    if (trashed.value) return 'It is in the trash: restore it first'
    return notActive(level) ?? (document.value?.read_only ? `${name} takes no changes now` : null)
  })
  useComing(() => !!failure.value || !!fixed.value)
  watch(failure, (now) => { if (now && !keeper.value && isTextAwaited('find')) meant() })
  return {
    words, document, keeper, elsewhere: computed(() => !!keeper.value?.state.elsewhere), fixed, failure, now, personal, trashed, visit,
    /** Whether its text is on its way: the page has the key of its find until then, which opens as it comes
     * (`textfind.ts`). */
    isOnItsWay: computed(() => !keeper.value && !failure.value),
    findSoon: () => { toText('find') },
    title: computed(() => (document.value ? titleOf(document.value) : '')),
    /** It is not in the level (any more). What was typed here is still shown, when there is any. */
    gone: computed(() => (failure.value?.code === 'DOCUMENT_NOT_FOUND' ? failure.value : null)),
    /** Let what was typed go: the page starts again from what the document holds. */
    letGo: () => { keeper.value?.drop() },
  }
}
