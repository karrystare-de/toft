// The views every level has, before any is saved: those the approved mockup shows.
import { computed, type Ref, ref } from 'vue'
import { get, inLevel, type Query } from '../../api'
import { usePoll } from '../../poll'
import { countIn } from './filters'
import type { ArtifactCount, View } from './shapes'

const view = (name: string, filter: object = {}): View => ({ name, filter: { level: 'all', ...filter }, columns: [], sort: null, pinned: false })
export const BROKEN = { broken: 'true' }
export const ALL = view('All')
const [BUILDING, TABLES, WEEK, TORN] = [
  view('Building', { stage: 'building' }), view('Lake tables', { type: 'lake_table' }),
  view('Changed this week', { since: '7d' }), view('Broken links', BROKEN),
]

export const askCounts = async (level: string, query: Query, signal: AbortSignal): Promise<ArtifactCount[]> =>
  (await get<{ counts: ArtifactCount[] }>(inLevel(level, 'artifacts', 'counts'), query, signal)).counts

/** Each with how many it shows (null until it is known). `whole` counts the whole level, which has
 * three of them; the others are asked for. */
export function useReady(level: string, whole: Ref<ArtifactCount[]>) {
  const asked = ref<Record<string, number>>({})
  for (const one of [WEEK, TORN]) {
    usePoll({
      ask: (signal) => askCounts(level, one.filter as Query, signal),
      got: (counts) => { asked.value[one.name] = countIn(counts, 'total') },
      every: () => 60_000,
    })
  }
  return computed(() => {
    const some = (filter: string, value: string | null = null) => (whole.value.length ? countIn(whole.value, filter, value) : null)
    return [
      { view: ALL, artifacts: some('total') }, { view: BUILDING, artifacts: some('stage', 'building') },
      { view: TABLES, artifacts: some('type', 'lake_table') },
      ...[WEEK, TORN].map((one) => ({ view: one, artifacts: asked.value[one.name] ?? null })),
    ]
  })
}
