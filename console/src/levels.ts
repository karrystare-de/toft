// The levels there are: personal and every tenant. Which one the page is in is in its address.
import { shallowRef } from 'vue'
import { answeredBy, Failure, get, UNREADABLE } from './api'
import { isPassing, meet, type PageKey } from './recognise'
import { visible } from './text'

export interface Level {
  name: string
  display_name: string | null
  /** Its key: Alt and the number, to nine. Personal is 1, and Global, which is no level, 0. */
  number: number
  /** Of a tenant alone: one of `COLOURS`. */
  colour: string | null
  status: string
  archived_at: string | null
  current: boolean
}
export interface Start {
  levels: Level[]
  selected: string | null
  /** The tenant that `TOFT_TENANT` holds the console to: no other is listed, and nothing of Personal's is
   * read but its numbers. */
  held_to?: string | null
  /** What a toft command starts with, as the owner types it (`TypedCommand`). */
  toft: string
  version: string
  /** Of the page that this toft has: it is another one after an update. */
  built: string
  /** What the page knows this console again by. */
  page?: PageKey
  /** Why the console is not at its usual address, or why that is another from now on: `usual`, the
   * one it takes when it can, and what is said of it. */
  address?: { usual: string | null; why: string | null; said: string | null }
  /** The look that is picked for every level (`look.ts`); null when it can't be told just now. */
  look?: string | null
}

export const start = shallowRef<Start | null>(null)

export async function loadStart(signal?: AbortSignal): Promise<Start> {
  const said = await get<Start>('/api/start', {}, signal)
  if (!meet(said.page)) throw new Failure(UNREADABLE)
  answeredBy(said)
  isPassing.value = !!said.address?.why && said.address.why !== 'unread'
  return said
}

/** The level the page opens in: the one named at the start, the one the shell is in, or the
 * first there is (personal). */
export const firstLevel = ({ levels, selected }: Start): string | null =>
  selected ?? levels.find((l) => l.current)?.name ?? levels[0]?.name ?? null

/** The address of a page of `level`, or of Global (null): `pageIn('acme', 'runs', id)`. Every
 * address in the page is made here, as a name may hold what an address reads as its own. */
export const pageIn = (level: string | null, ...path: string[]): string =>
  [level === null ? '/global' : `/l/${encodeURIComponent(level)}`, ...path.map(encodeURIComponent)].join('/')

/** An address with a query, as `RouterLink` and the router take it. */
export function withQuery(address: string, query: Record<string, unknown>): string {
  const given = new URLSearchParams(Object.entries(query).map(([key, value]) => [key, String(value)])).toString()
  return given ? `${address}?${given}` : address
}

export const levelNamed = (name: string): Level | undefined => start.value?.levels.find((one) => one.name === name)
export const labelOf = (level: string): string => (level === 'personal' ? 'Personal' : level)

/** Why nothing in a level can be changed, and the command that ends it: it is archived, say; null
 * while it can. */
export function notActive(level: string): string | null {
  const status = levelNamed(level)?.status
  if (!status || status === 'active') return null
  const until = status === 'archived' ? ` until you run ${start.value?.toft ?? 'toft'} tenant unarchive ${level}` : ''
  return visible(`${labelOf(level)} is ${status}: nothing in it can be changed${until}`)
}
