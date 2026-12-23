// A level's scopes and what they take, as the pages of screen 33 show them.
import { computed, ref, shallowRef } from 'vue'
import { get, inLevel, post } from '../../api'
import type { Choice } from '../../components/ChoiceRow.vue'
import { notActive } from '../../levels'
import { attempt } from '../../notices'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import type { ScopeLine, Scopes, Sized } from './shapes'

/** How often a page asks again: soon while sizes are on their way, else now and then. */
export const every = (left: number): number => (left ? 1500 : 15_000)

/** How often something was changed from here. Each page that shows scopes asks again when it was:
 * a call may end, or be undone, on another page than the one it was started on. */
export const touched = ref(0)
export const touch = (): void => { touched.value += 1 }

/** The level's scopes, with their sizes as they come. */
export function useScopes(level: string) {
  const found = shallowRef<Scopes | null>(null)
  useKept('scopes', found)
  const { failure } = usePoll<Scopes>({
    ask: (signal) => get(inLevel(level, 'storage', 'scopes'), {}, signal),
    got: (answer) => { found.value = answer },
    every: () => every(found.value?.left ?? 0),
    soon: () => !!found.value?.left,
    key: () => touched.value,
  })
  const used = computed(() => {
    const all = found.value
    return all ? all.scopes.reduce((sum, { bytes }) => sum + (bytes ?? 0), all.trash.bytes) : null
  })
  return { found, used, failure }
}

/** Count the sizes again: all, or that of one scope. They are not worked out again by themselves. */
export async function countAgain(level: string, scope?: string): Promise<void> {
  await attempt(() => post(inLevel(level, 'storage', 'sizes'), scope ? { scope } : {}))
  touch()
}

export const KINDS = ['folder', 'project', 'lake', 'runtime', 'store', 'temp']
const STATUSES = ['open', 'done', 'archived']
const CLASSES = ['public', 'internal', 'confidential', 'restricted']
/** What stands for a scope nobody classified. */
export const UNSET = 'not set'
export const classOf = ({ classification }: Pick<ScopeLine, 'classification'>): string => classification ?? UNSET

export const FILTERS = ['text', 'kind', 'status', 'classification'] as const
export type Filters = Record<(typeof FILTERS)[number], string>

/** Whether `scope` is one that `filters` ask for; `but` leaves one out, to count its choices. */
export function answers(scope: ScopeLine, filters: Filters, but?: keyof Filters): boolean {
  const text = filters.text.toLowerCase()
  return (but === 'kind' || !filters.kind || scope.kind === filters.kind)
    && (but === 'status' || !filters.status || scope.status === filters.status)
    && (but === 'classification' || !filters.classification || classOf(scope) === filters.classification)
    && (!text || `${scope.name}\n${scope.purpose ?? ''}`.toLowerCase().includes(text))
}

/** The choices of a filter, each with how many scopes it would show. */
export function choicesOf(filter: 'kind' | 'status' | 'classification', scopes: readonly ScopeLine[], filters: Filters): Choice[] {
  const rows = scopes.filter((scope) => answers(scope, filters, filter))
  const valueOf = (scope: ScopeLine) => (filter === 'classification' ? classOf(scope) : scope[filter])
  const values = { kind: KINDS, status: STATUSES, classification: [...CLASSES, UNSET] }[filter]
  return [
    { value: '', label: 'All', count: rows.length },
    ...values.map((value) => ({ value, label: value, count: rows.filter((scope) => valueOf(scope) === value).length })),
  ]
}

const OF_TOFT: Record<string, string> = {
  lake: 'A lake: its tables are written with toft dataset, and nothing else writes in it (LAKE_READ_ONLY).',
  runtime: 'A runtime: toft runtimes makes and mends it, and nobody else writes in it (RUNTIME_MANAGED).',
  store: 'The package store: toft runtimes fills and empties it, and nobody else writes in it (RUNTIME_MANAGED).',
  temp: 'A temp scope: a call’s own, which toft removes when it is done (TEMP_MANAGED).',
}
/** Why nothing in a scope is changed here; null for one of the owner's own in a level that can be
 * changed. `of`: the level it is of. */
export function whyFixed(scope: Pick<ScopeLine, 'kind' | 'owner'>, level: string, of = level): string | null {
  if (of !== level) return 'Personal’s: read-only in a tenant. Open it in Personal to change it.'
  const kept = OF_TOFT[scope.kind] ?? (scope.owner && `It belongs to ${scope.owner}, and only its operations write in it (SCOPE_OWNED).`)
  return kept || notActive(level)
}
export const ownerOf = ({ owner }: Pick<ScopeLine, 'owner'>): string => owner ?? 'you'

/** How the page addresses a scope: personal's own by its level too, from a tenant. */
export const addressOf = (name: string, personal: boolean): string => (personal ? `personal:${name}` : name)

/** The oldest of some sizes: what they add up to is as old as that. */
export const oldestOf = (sizes: readonly Sized[]): string | null =>
  sizes.reduce<string | null>((oldest, { sized_at: at }) => (at && (!oldest || at < oldest) ? at : oldest), null)
