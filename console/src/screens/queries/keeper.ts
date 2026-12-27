// What keeps SQL that is typed and not saved: the draft of a query, or of the new one (`typed.ts`,
// plugins/query/README.md).
import { shallowReactive } from 'vue'
import type { Look } from '../../components/SavedSign.vue'
import { timed } from '../../time'
import { type Keeper as KeeperOf, keepTyped } from '../../typed'
import { changedSince } from '../../undos'
import { ENGINES, type LeftOut, type Typed } from './shapes'

const LONGEST = 15_000 // ms while the typing goes on: each time all of its SQL is sent

/** The edited text of a query. */
export interface Edit {
  sql: string
  /** The query's latest revision when the edit began: a save says that it is made from it. */
  after: number
  /** The revision whose text it began as. */
  rev: number
}
/** The text of a level's Scratch page: no save takes it away. */
export interface ScratchText { sql: string }
/** A query that is not there yet, as its form has it. */
export interface NewText {
  sql: string
  name: string
  engine: string
  description: string
}
/** What was typed for a query whose name another one has now. */
export interface Left { id: string; name: string; engine: string; keeper: Keeper<Edit> }

/** What the draft has of `text`, when it does not have `out`. */
function without<T extends { sql: string }>(text: T, { lines, texts }: LeftOut): T {
  const sql = text.sql.split('\n').filter((_, i) => !lines.includes(i + 1)).join('\n')
  return { ...text, sql, ...Object.fromEntries(texts.map((name) => [name, ''])) }
}
export type Keeper<T> = KeeperOf<T, Typed>
const keep = <T extends { sql: string }>(level: string, of: string, read: (typed: Typed) => T | null): Keeper<T> => keepTyped<T, Typed, LeftOut>({
  level, path: ['queries', of], isIts: (now) => now.of === of, read, without, longest: LONGEST, none: { discard: true }, plain: ({ sql }) => sql,
  words: (text) => JSON.stringify({ ...text, after: 0, rev: 0 }), // which revision it was made from is no word of it
})

export const NEW = 'new' // what the server calls the query that is not there yet
export const SCRATCH = 'scratch' // and the text of a level's Scratch page

/** All there are, by level and by the query's id, which a rename leaves as it is. */
const edits = shallowReactive(new Map<string, Keeper<Edit>>())
const news = shallowReactive(new Map<string, Keeper<NewText>>())
const scratches = shallowReactive(new Map<string, Keeper<ScratchText>>())
const keyOf = (level: string, of: string) => `${level} ${of}`

/** The one of a query, by its id. */
export function editOf(level: string, id: string): Keeper<Edit> {
  const found = edits.get(keyOf(level, id)) ?? keep<Edit>(level, id, ({ sql, after, rev }) =>
    (sql === null ? null : { sql, after: after ?? 0, rev: rev ?? after ?? 0 }))
  edits.set(keyOf(level, id), found)
  return found
}
/** The one of a level's new query. */
export function newOf(level: string): Keeper<NewText> {
  const found = news.get(level) ?? keep<NewText>(level, NEW, ({ sql, name, engine, description }) =>
    (sql === null ? null : { sql, name: name ?? '', engine: engine ?? ENGINES[0], description: description ?? '' }))
  news.set(level, found)
  return found
}
/** The one of a level's Scratch page. */
export function scratchOf(level: string): Keeper<ScratchText> {
  const found = scratches.get(level) ?? keep<ScratchText>(level, SCRATCH, ({ sql }) => (sql === null ? null : { sql }))
  scratches.set(level, found)
  return found
}
/** Whether the text of a Scratch page is kept: how its line looks, and what it says, for `TimedWords`. */
export function keptSaid({ phase, isPartly, keptAt }: Keeper<ScratchText>['state'], isFixed: boolean, hasText: boolean): [look: Look, said: string] {
  if (isFixed || phase === 'apart') return ['bad', 'Not kept']
  if (phase === 'failing') return ['bad', isPartly ? 'Not all of it is kept' : 'Not kept']
  if (phase !== 'kept') return ['busy', 'Typing…']
  return ['good', keptAt && hasText ? `Kept, ${timed(keptAt)}` : 'Kept as you type']
}
/** What is typed and not saved, as far as this page knows; undefined when it does not. */
export const typedOf = (level: string, id: string): Edit | null | undefined => edits.get(keyOf(level, id))?.state.text
export const typedNew = (level: string): NewText | null | undefined => news.get(level)?.state.text

/** For the Undo of a first save, which archives the query: refuse while an edit of it waits here, as
 * the console does for one that it has. */
export function refuseTyped(level: string, id: string): void {
  if (typedOf(level, id)) throw changedSince('an edit of it was typed since, and is not saved')
}

/** For a test: a page that starts anew has none. */
export function forgetKeepers(): void {
  for (const one of [...edits.values(), ...news.values(), ...scratches.values()]) one.drop()
  for (const kind of [edits, news, scratches]) kind.clear()
}
