// What the list of the library shows: all there is comes in one answer, so its filters, its counts
// and its order are the page's own, and each is there at once.
import type { Choice } from '../../components/ChoiceRow.vue'
import { tagsOf } from '../artifacts/filters'
import { type Group, GROUPS, groupOf } from './kinds'
import { bareOf, type Line, type Use } from './shapes'

export interface Filters { text: string; type: string; level: string; status: string; tags: string; sort: string }
export type Filter = Exclude<keyof Filters, 'sort'>
export const STATUSES = [['', 'In use'], ['archived', 'Archived'], ['superseded', 'Superseded'], ['all', 'All of these'], ['trashed', 'In the trash']] as const

const has = {
  text: ({ title, name, source, tags }: Line, text: string) => {
    const all = [bareOf(title), name, source, ...tags.map((tag) => `#${tag}`)].join('\n').toLocaleLowerCase()
    return text.toLocaleLowerCase().split(/\s+/).every((word) => all.includes(word))
  },
  type: (line: Line, type: string) => !type || groupOf(line.name, line.kind) === type,
  level: ({ level }: Line, of: string) => !of || (level === 'personal') === (of === 'personal'),
  status: ({ status }: Line, of: string) => (of === 'all' ? status !== 'trashed' : status === (of || 'active')),
  // a tag holds those under it: `lake` finds `lake/meetings`
  tags: ({ tags }: Line, picked: string) => tagsOf(picked).every((one) => tags.some((tag) => tag === one || tag.startsWith(`${one}/`))),
}
/** Whether the filters leave `line`, but for the one named `but`. */
export const leaves = (line: Line, filters: Filters, but?: Filter): boolean =>
  (Object.keys(has) as Filter[]).every((name) => name === but || has[name](line, filters[name]))

const by = (used: Record<string, Use[]>) => ({
  title: (line: Line) => bareOf(line.title).toLocaleLowerCase(),
  size: (line: Line) => line.bytes ?? 0,
  used: (line: Line) => used[line.id]?.length ?? 0,
  added: (line: Line) => line.restore_by ?? line.added_at ?? line.updated,
})
export type Column = keyof ReturnType<typeof by>
export interface Sort { column: Column; down: boolean }
/** `-size`: the largest first. Nothing: what was added last. */
export function sortOf(text: string): Sort {
  const column = text.replace(/^-/, '')
  return column === 'title' || column === 'size' || column === 'used' || column === 'added'
    ? { column, down: text.startsWith('-') }
    : { column: 'added', down: true }
}
/** What pressing the head of `column` sorts by: the other way round when it does already. */
export function sorted({ column: now, down }: Sort, column: Column): string {
  const to = now === column ? !down : column !== 'title'
  return column === 'added' && to ? '' : `${to ? '-' : ''}${column}`
}

export function rowsOf(files: readonly Line[], uses: Record<string, Use[]>, filters: Filters): Line[] {
  const { column, down } = sortOf(filters.sort)
  const value = by(uses)[column]
  const order = (a: Line, b: Line) => {
    const [one, two] = [value(a), value(b)]
    if (typeof one === 'string' && typeof two === 'string' && column === 'title') return one.localeCompare(two)
    return one < two ? -1 : one > two ? 1 : 0
  }
  return files.filter((line) => leaves(line, filters)).sort((a, b) => (down ? -1 : 1) * order(a, b) || bareOf(a.title).localeCompare(bareOf(b.title)))
}

/** The values of each filter, with how many files each leaves. */
export function choicesOf(files: readonly Line[], filters: Filters, level: string) {
  const count = (but: Filter, of: (line: Line) => boolean) => files.filter((line) => leaves(line, filters, but) && of(line)).length
  const types: Choice[] = [
    { value: '', label: 'All types', count: count('type', () => true) },
    ...(Object.keys(GROUPS) as Group[]).filter((group) => group === filters.type || files.some((line) => groupOf(line.name, line.kind) === group))
      .map((group) => ({ value: group, label: GROUPS[group], count: count('type', (line) => groupOf(line.name, line.kind) === group) })),
  ]
  const levels: Choice[] = [['', 'Both'], ['tenant', level], ['personal', 'Personal']].map(([value = '', label = '']) =>
    ({ value, label, count: count('level', (line) => has.level(line, value)) }))
  const statuses: Choice[] = STATUSES.map(([value, label]) => ({ value, label, count: count('status', (line) => has.status(line, value)) }))
  return { types, levels, statuses }
}
/** The tags of the files that the other filters leave, the most used first. */
export function tagsUsed(files: readonly Line[], filters: Filters): string[] {
  const uses = new Map<string, number>()
  for (const line of files) if (leaves(line, filters, 'tags')) for (const tag of line.tags) uses.set(tag, (uses.get(tag) ?? 0) + 1)
  return [...uses].sort(([a, one], [b, two]) => two - one || a.localeCompare(b)).map(([tag]) => tag)
}
