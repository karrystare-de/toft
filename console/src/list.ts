// The rows of a list screen: the newest page is asked again and again, an older one when the
// reader wants more. Every row belongs to the question the list answers.
import { computed, ref, shallowRef, watch } from 'vue'
import { failureOf, type Issue } from './api'
import { useAsked } from './behind'
import { usePoll } from './poll'
import { useKept } from './visits'

export interface Page<Row> {
  rows: Row[]
  /** Whether there are older ones after these. */
  more: boolean
}
interface List<Row, Question> {
  /** What the list is to show (its filters). When this is another, the list starts anew. */
  question: () => Question
  /** A page of what `question` finds: the newest rows, or those older than the row `before`. */
  ask: (question: Question, before: string | undefined, signal: AbortSignal) => Promise<Page<Row>>
  /** A row's id. Ids sort as the rows do, the newest last (`run_id` begins with its time). */
  id: (row: Row) => string
  /** Milliseconds until the newest page is asked again. */
  every: (rows: readonly Row[]) => number
}
interface Shown<Row, Question> {
  of: Question
  rows: Row[]
  more: boolean
}

/** The list of a page, for as long as the page is open, and when the reader comes back to it.
 * A page has one. */
export function useList<Row, Question>({ question, ask, id, every }: List<Row, Question>) {
  const shown = shallowRef<Shown<Row, Question> | null>(null)
  const rows = computed(() => shown.value?.rows ?? [])
  useKept('list', shown)
  /** What is shown, when it answers `of`: a question that says the same is the same. */
  const answering = (of: Question) =>
    shown.value && JSON.stringify(shown.value.of) === JSON.stringify(of) ? shown.value : null
  const older = { failure: shallowRef<Issue | null>(null), loading: ref(false) }
  let asked: AbortController | undefined

  const { failure } = usePoll({
    ask: async (signal) => {
      const of = question()
      return { of, page: await ask(of, undefined, signal) }
    },
    got: ({ of, page }) => {
      const now = answering(of)
      const had = now && !missed(now.rows, page, id) ? now : null
      if (!had) stopOlder()
      const longer = had && page.more && had.rows.length > page.rows.length
      shown.value = {
        of,
        rows: had ? merged(had.rows, page, id) : page.rows,
        more: longer ? had.more : page.more,
      }
    },
    every: () => every(rows.value),
    key: question,
  })

  function stopOlder(): void {
    asked?.abort()
    older.loading.value = false
    older.failure.value = null
  }
  /** Add the page after the last row. It is asked with the question of the rows it goes to, and
   * dropped when the list is another's by the time it comes. */
  async function loadOlder(): Promise<void> {
    const to = shown.value
    const last = to?.rows.at(-1)
    if (!to || last === undefined || older.loading.value) return
    stopOlder()
    older.loading.value = true
    const mine = (asked = new AbortController())
    try {
      const page = await ask(to.of, id(last), mine.signal)
      const now = answering(to.of)
      if (mine.signal.aborted || !now) return
      shown.value = { ...now, rows: merged(now.rows, page, id, id(last)), more: page.more }
    } catch (error) {
      if (!mine.signal.aborted) older.failure.value = failureOf(error)
    } finally {
      if (!mine.signal.aborted) older.loading.value = false
    }
  }

  const loading = computed(() => !answering(question()))
  useAsked({
    behind: () => loading.value,
    failure: () => failure.value,
    question: () => JSON.stringify(question()),
    further: () => {
      if (loading.value || older.failure.value || !shown.value?.more) return false
      void loadOlder()
      return true
    },
  })
  return {
    rows,
    more: computed(() => !!shown.value?.more),
    failure,
    loading, // nothing has come yet for the question
    loadOlder,
    olderLoading: older.loading,
    olderFailure: older.failure,
  }
}

const PAGE = 50
/** Rows one list shows at most: more are found by a filter. */
export const MOST = 1000

/** The rows of a list that the reader sorts: all that are shown are asked for again, as the order
 * may change anywhere. `more` doubles them, up to `MOST`. */
export function useSortedList<Row, Question>({ question, ask, every, own, name = 'sorted', isWaitedFor = () => true }: {
  /** What the list is to show: its filters and its sort. */
  question: () => Question
  ask: (question: Question, limit: number, signal: AbortSignal) => Promise<Page<Row>>
  every: () => number
  /** Why it got no answer is shown by who asks, where the rows would be. */
  own?: 'failure'
  /** Its own on a page that has two of them. */
  name?: string
  /** Whether who walks the rows of the page waits for these: not while others stand above them. */
  isWaitedFor?: () => boolean
}) {
  const said = () => JSON.stringify(question())
  const limit = ref(PAGE)
  const shown = shallowRef<{ of: string; limit: number; page: Page<Row> } | null>(null)
  useKept(name, shown)
  watch(said, (now) => { limit.value = shown.value?.of === now ? shown.value.limit : PAGE }, { immediate: true })
  const { failure, now } = usePoll({
    own,
    ask: async (signal) => {
      const [of, upTo] = [said(), limit.value]
      return { of, limit: upTo, page: await ask(question(), upTo, signal) }
    },
    got: (answer) => { shown.value = answer },
    every,
    key: () => [said(), limit.value].join(' '),
  })
  const loading = computed(() => shown.value?.of !== said())
  const loadingMore = computed(() => !loading.value && shown.value?.limit !== limit.value)
  const loadMore = () => { limit.value = Math.min(2 * limit.value, MOST) }
  useAsked({
    behind: () => loading.value && isWaitedFor(),
    failure: () => (isWaitedFor() ? failure.value : null),
    question: said,
    further: () => {
      if (loading.value || failure.value || !shown.value?.page.more || limit.value >= MOST) return false
      if (!loadingMore.value) loadMore()
      return true
    },
  })
  return {
    rows: computed(() => shown.value?.page.rows ?? []),
    more: computed(() => !!shown.value?.page.more),
    failure,
    loading, // nothing has come yet for the question
    loadingMore,
    /** Whether it shows as many as one list does. */
    full: computed(() => limit.value >= MOST),
    loadMore,
    now,
  }
}

/** Whether the newest page no longer reaches the rows there are: runs between may be on neither. */
const missed = <Row>(rows: readonly Row[], page: Page<Row>, id: (row: Row) => string): boolean => {
  const [oldest, newest] = [page.rows.at(-1), rows[0]]
  return page.more && !!oldest && !!newest && id(oldest) > id(newest)
}

/** `rows` with `page` in its place: the page is what there is now from its newest row (or from
 * just before the row `before`) down to its oldest, or to the end without `more`. A row loaded
 * earlier in that stretch and not on the page is no answer to the question any more. */
export function merged<Row>(
  rows: readonly Row[], page: Page<Row>, id: (row: Row) => string, before?: string,
): Row[] {
  const last = page.rows.at(-1)
  const oldest = page.more && last !== undefined ? id(last) : ''
  const newer = before ? rows.filter((r) => id(r) >= before) : []
  const older = rows.filter((r) => id(r) < oldest)
  return [...newer, ...page.rows, ...older]
}
