// The filters of the artifacts list, as the page shows them and `artifacts.find` takes them.
import type { Query } from '../../api'
import type { Choice } from '../../components/ChoiceRow.vue'
import { choicesFrom } from '../../counts'
import { inWords, many, number } from '../../text'
import type { ArtifactCount } from './shapes'
import type { Filters } from './views'

/** An age, which `artifacts.find` takes too: a saved view with one means the same tomorrow. */
export const DATES: Choice[] = [
  { value: '', label: 'Any date' }, { value: '1d', label: '24 hours' }, { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
]
/** The filters beside the list: their name, and the act that goes to each. */
export const FACETS = [
  { filter: 'type', name: 'Type', act: 'type' },
  { filter: 'kind', name: 'Kind', act: 'kind' },
  { filter: 'stage', name: 'Stage', act: 'stage' },
  { filter: 'level', name: 'Level', act: 'level' },
  { filter: 'status', name: 'Status', act: 'status' },
] as const
export const STATUSES = ['active', 'superseded', 'archived']

export const tagsOf = (tags: string): string[] => tags.split(',').map((tag) => tag.trim()).filter(Boolean)

/** What the list is asked for: of every level it reads when none is picked. */
export function questionOf(filters: Filters): Query {
  return { ...filters, columns: null, level: filters.level || 'all' }
}

export const countIn = (counts: ArtifactCount[], filter: string, value: string | null = null): number =>
  counts.find((count) => count.filter === filter && count.value === value)?.artifacts ?? 0

/** What a page says it lists: how many of `what` ("document") the level called `name` has, by its
 * `counts`, and how many of personal's it sees. */
export function scopeOf(what: string, counts: ArtifactCount[], name: string, inTenant: boolean): string {
  if (!counts.length) return `The ${what}s of ${name}.`
  const says = (n: number, where: string) => `${many(n, what)} ${where}`
  const [own, personal] = [countIn(counts, 'level', 'tenant'), countIn(counts, 'level', 'personal')]
  if (!inTenant) return `${says(own + personal, 'in Personal')}. Every tenant sees them, read-only.`
  return `${says(own, `in ${name}`)}, plus ${number(personal)} from Personal (read-only here).`
}

/** The values of a filter to pick from, with how many artifacts each leaves. Without a status
 * picked, only active ones are listed; `all` is of every status. `own` is the level's name. */
export function choicesOf(
  filter: string, picked: string, counts: ArtifactCount[], stages: readonly string[], own: string,
): Choice[] {
  const counted = counts.length
    ? counts.flatMap(({ filter: of, value, artifacts }) => (of === filter && value !== null ? [{ value, count: artifacts }] : []))
    : null
  if (filter === 'status') {
    const [all, ...each] = choicesFrom(picked === 'all' ? '' : picked, counted, { order: STATUSES })
    const active = each.find(({ value }) => value === 'active')
    return [
      { value: '', label: 'active', count: counted ? (active?.count ?? 0) : undefined },
      ...each.filter(({ value }) => value !== 'active'),
      { value: 'all', label: 'Any status', count: all?.count },
    ]
  }
  // not every artifact has a kind or a stage: those without are in no value's count
  const some = filter === 'kind' || filter === 'stage'
  return choicesFrom(picked, counted, {
    total: !some ? undefined : picked ? null : countIn(counts, 'total'),
    order: filter === 'stage' ? stages : filter === 'level' ? ['tenant', 'personal'] : [],
    label: (value) => (filter === 'stage' ? inWords(value) : filter !== 'level' ? value : value === 'personal' ? 'Personal' : own),
  })
}
