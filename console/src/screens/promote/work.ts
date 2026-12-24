// What the owner is about to promote, kept in the page's memory alone: what they picked, what they
// changed in each copy, and what the last scan said of it. The scan says what is open and the
// page only what is left of that: once something changed, it is scanned again before anything is
// copied.
import { replaced } from './lines'
import type { Call, Copy, Part, Thing } from './shapes'

/** The owner's own of one copy: its name, its texts by part, and whether it is left out. */
export interface Mine {
  name?: string
  parts: Record<string, string>
  out: boolean
}
/** A scan, with what of the owner's it looked at, by the original's id. */
export interface Scan {
  runId: string | null
  copies: Record<string, Copy>
  of: Record<string, Mine>
}
export interface Work {
  picked: Thing[]
  mine: Record<string, Mine>
  /** The texts of the originals, as they came while the copy had none of its own. */
  originals: Record<string, Record<string, string | null>>
  scan: Scan | null
}

export const nothing = (): Work => ({ picked: [], mine: {}, originals: {}, scan: null })
const none: Mine = { parts: {}, out: false }
export const mineOf = (work: Work, id: string): Mine => work.mine[id] ?? none

export const pick = (work: Work, thing: Thing): Work => ({
  ...work,
  picked: work.picked.some(({ id }) => id === thing.id) ? work.picked.filter(({ id }) => id !== thing.id) : [...work.picked, thing],
})
/** Without what was copied, or is not to be any more; the rest is as it was. */
export function without(work: Work, ids: readonly string[]): Work {
  const kept = <T>(of: Record<string, T>) => Object.fromEntries(Object.entries(of).filter(([id]) => !ids.includes(id)))
  return { ...work, picked: work.picked.filter(({ id }) => !ids.includes(id)), mine: kept(work.mine), originals: kept(work.originals) }
}

// -- the owner's changes -----------------------------------------------------------------------------

/** `now` in the place of what the owner had of a copy. What is the original's again is no change. */
export function change(work: Work, id: string, now: Partial<Mine>): Work {
  const made = { ...mineOf(work, id), ...now }
  if (made.name === undefined || made.name === work.scan?.copies[id]?.original) delete made.name
  const was = work.originals[id] ?? {}
  made.parts = Object.fromEntries(Object.entries(made.parts).filter(([part, text]) => text !== was[part]))
  return { ...work, mine: { ...work.mine, [id]: made } }
}
export const say = (work: Work, id: string, part: string, text: string): Work =>
  change(work, id, { parts: { ...mineOf(work, id).parts, [part]: text } })

/** `by` in the place of `whole` in every text of a copy, and in how many places. */
export function replace(work: Work, id: string, whole: string, by: string): { work: Work; places: number } {
  let places = 0
  const parts = { ...mineOf(work, id).parts }
  for (const { name } of partsOf(work, id)) {
    const text = textOf(work, id, name)
    const now = text === null ? null : replaced(text, whole, by)
    if (!now?.places) continue
    places += now.places
    parts[name] = now.text
  }
  return { work: places ? change(work, id, { parts }) : work, places }
}

// -- what a copy is now ------------------------------------------------------------------------------

export const partsOf = (work: Work, id: string): Part[] => work.scan?.copies[id]?.parts ?? []
export const nameOf = (work: Work, id: string): string =>
  mineOf(work, id).name ?? work.scan?.copies[id]?.original ?? work.picked.find((thing) => thing.id === id)?.name ?? ''
/** A text of the copy; null for one that the page was not given. */
export const textOf = (work: Work, id: string, part: string): string | null =>
  mineOf(work, id).parts[part] ?? work.originals[id]?.[part] ?? null
export const isChanged = (work: Work, id: string): boolean =>
  mineOf(work, id).name !== undefined || Object.keys(mineOf(work, id).parts).length > 0
/** How many of what is picked have changes that leaving the page would lose. */
export const unsaved = (work: Work): number => work.picked.filter(({ id }) => isChanged(work, id)).length

const same = (one: Mine, other: Mine): boolean =>
  one.name === other.name && Object.keys(one.parts).length === Object.keys(other.parts).length &&
  Object.entries(one.parts).every(([part, text]) => other.parts[part] === text)
export const sameMine = (one: Mine, other: Mine): boolean => one.out === other.out && same(one, other)
/** Whether the last scan did not look at the copy as it is. */
export function isStale(work: Work, id: string): boolean {
  const [mine, copy, seen] = [mineOf(work, id), work.scan?.copies[id], work.scan?.of[id]]
  if (mine.out) return false
  // one that was left out had no look at its name, nor at what it needs beside it
  if (!copy || !seen || seen.out || !same(mine, seen)) return true
  return copy.name_problem !== null && hadATwin(work, copy)
}
/** Whether another copy had the name of this one, and has it no more. */
const hadATwin = (work: Work, copy: Copy): boolean =>
  Object.values(work.scan?.copies ?? {}).some((other) =>
    other.id !== copy.id && other.type === copy.type && keyOf(other.name) === keyOf(copy.name) &&
    !work.scan?.of[other.id]?.out && (mineOf(work, other.id).out || keyOf(nameOf(work, other.id)) !== keyOf(other.name)))
const keyOf = (name: string): string => name.normalize('NFC').toLowerCase()

export type State = 'out' | 'stale' | 'problem' | 'findings' | 'name' | 'clean'
export function stateOf(work: Work, id: string): State {
  if (mineOf(work, id).out) return 'out'
  if (isStale(work, id)) return 'stale'
  const copy = work.scan?.copies[id]
  if (copy?.problem) return 'problem'
  if (copy?.count) return 'findings'
  return copy?.name_problem ? 'name' : 'clean'
}

export interface Verdict {
  /** What stands in the way of a copy, the first thing to do; `clean` when nothing does. */
  is: 'out' | 'stale' | 'findings' | 'problem' | 'name' | 'clean'
  going: number
  /** Copies that it is about, and what was found in them all. */
  about: number
  findings: number
}
export function verdictOf(work: Work): Verdict {
  const ids = work.picked.map(({ id }) => id)
  const states = ids.map((id) => stateOf(work, id)).filter((state) => state !== 'out')
  const of = (state: State) => states.filter((one) => one === state).length
  const findings = ids.filter((id) => stateOf(work, id) === 'findings').reduce((sum, id) => sum + (work.scan?.copies[id]?.count ?? 0), 0)
  const is = !states.length ? 'out' : (['stale', 'findings', 'problem', 'name'] as const).find(of) ?? 'clean'
  return { is, going: states.length, about: is === 'out' ? 0 : of(is), findings }
}

/** The next copy with something to do, after one was left out. */
export const nextToDo = (work: Work): string | undefined =>
  work.picked.map(({ id }) => id).find((id) => ['findings', 'problem', 'name'].includes(stateOf(work, id)))

// -- a scan ------------------------------------------------------------------------------------------

/** What a scan, or the promote, is asked with. Each copy says which original the owner saw: one
 * that changed since is not copied unseen. */
export function askedOf(work: Work): { items: string[]; copies: Record<string, object> } {
  const items = work.picked.map(({ id }) => id)
  const copies = Object.fromEntries(items.flatMap((id) => {
    const { name, parts, out } = mineOf(work, id)
    const seen = work.scan?.copies[id]?.seen
    const said = { ...(seen && { seen }), ...(name !== undefined && { name }), ...(Object.keys(parts).length && { parts }), ...(out && { leave_out: true }) }
    return Object.keys(said).length ? [[id, said]] : []
  }))
  return { items, copies }
}

/** The work after a scan of what it was when that was `asked`. A credential the owner typed came
 * back covered, and is so in the copy from here on; what they changed meanwhile stays theirs. */
export function scanned(work: Work, asked: Work, call: Call): Work {
  const [mine, originals, of] = [{ ...work.mine }, { ...work.originals }, {} as Scan['of']]
  const copies = Object.fromEntries(call.copies.map((copy) => [copy.id, copy]))
  for (const copy of call.copies) {
    const [sent, now] = [mineOf(asked, copy.id), mineOf(work, copy.id)]
    const texts = Object.fromEntries(copy.parts.map(({ name, text }) => [name, text]))
    const told = (part: string, text: string) => texts[part] ?? text
    const seen: Mine = {
      out: copy.leave_out,
      ...(sent.name !== undefined && { name: copy.name }),
      parts: Object.fromEntries(Object.entries(sent.parts).map(([part, text]) => [part, told(part, text)])),
    }
    of[copy.id] = seen
    mine[copy.id] = {
      out: now.out,
      ...(now.name !== undefined && { name: now.name === sent.name ? copy.name : now.name }),
      parts: Object.fromEntries(Object.entries(now.parts).map(([part, text]) => [part, text === sent.parts[part] ? told(part, text) : text])),
    }
    const untouched = Object.entries(texts).filter(([part]) => !(part in sent.parts))
    originals[copy.id] = { ...originals[copy.id], ...Object.fromEntries(untouched) }
  }
  return { ...work, mine, originals, scan: { runId: call.run_id, copies, of } }
}
/** The work with nothing of the last scan holding any more: something outside of the page changed. */
export const doubted = (work: Work): Work => (work.scan ? { ...work, scan: { ...work.scan, of: {} } } : work)
