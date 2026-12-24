// How far a table's rows can be trusted: the one place that says it, for the list and for the
// table's own page. "Contract kept" stands only where toft knows it: the write that made these very
// rows tested them by the contract they have now, or a check of both did since; every rule ran, and
// none that must hold was broken; and nothing that was looked for is still to be told.
import type { Check, Fact, Last, Promised, Write, Written } from './shapes'

export type Trust =
  | 'writing' | 'refused' | 'failed' | 'broken' | 'untested' | 'stale' | 'warned' | 'kept'
  | 'outside' | 'unchecked' | 'none' | 'unreadable' | 'unread' | 'looking' | 'untold' | 'personal'
/** What a list shows by. A table of which too little is known yet is in none of these. */
export type Group = 'look' | 'kept' | 'none'

const WORDS: Record<Trust, [label: string, look: string, group: Group | null]> = {
  writing: ['being written', 'is-running', null],
  refused: ['last write refused', 'is-failed', 'look'],
  failed: ['last write failed', 'is-failed', 'look'],
  broken: ['check failed', 'is-failed', 'look'],
  untested: ['not checked', 'is-partial', 'look'],
  stale: ['not checked yet', 'is-partial', 'look'],
  warned: ['kept, with warnings', 'is-partial', 'look'],
  kept: ['contract kept', 'is-success', 'kept'],
  outside: ['written outside toft', 'is-partial', 'look'],
  unchecked: ['not checked yet', 'is-partial', 'look'],
  none: ['no contract', '', 'none'],
  unreadable: ['contract can’t be read', 'is-failed', 'look'],
  unread: ['can’t be read', 'is-failed', 'look'],
  looking: ['looking…', '', null],
  untold: ['can’t be told now', '', null],
  personal: ['told in Personal', '', null],
}
export const labelOf = (trust: Trust): string => WORDS[trust][0]
export const lookOf = (trust: Trust): string => WORDS[trust][1]

/** What run history says of the level's tables: until it is there, or when it can't be had, which. */
export type Known = Last | 'looking' | 'untold'
/** A rule that did not hold: how many rows broke it, or null when it could not run. */
export interface Went { place: number; violations: number | null }
/** What tested rows by the rules of the contract they have, when, and how the rules went. */
export interface Tested { by: 'write' | 'check'; run: string | null; at: string | null; broken: Went[] }
export interface Judged {
  trust: Trust
  /** While it is written: the one of the rows that are there until then. */
  group: Group | null
  /** The last write that was meant. */
  lastWrite?: Write
  tested?: Tested
}

/** `4:- 2:6`: rule 4 could not run, and 6 rows broke rule 2 (`rulesets.broken` in the plugin). */
export const wentOf = (broken: string | null | undefined): Went[] =>
  [...(broken ?? '').matchAll(/(\d+):(\d+|-)/g)].map(([, place, n]) => ({ place: Number(place), violations: n === '-' ? null : Number(n) }))

const time = (iso: string | null): number => (iso ? Date.parse(iso) : 0)
const endOf = (run: Write): number => time(run.finished_at ?? run.started_at)
type Told = Pick<Written, 'at' | 'outside' | 'run_id'> & { table: string; table_id: string; contract: Promised }

/** The last write of the table: the one that runs, or that ended last, of the two that it may be. */
function newestOf({ table, table_id: id }: Told, last: Last): Write | undefined {
  const [kept, named] = [last.writes[id], last.named[table]]
  if (!kept || !named || kept.status === 'running') return kept ?? named
  return named.status === 'running' || endOf(named) > endOf(kept) ? named : kept
}
/** Whether it ended badly after these rows were written, so that they are not what was meant. One
 * that made them and failed after that did write what it meant. */
const wentWrong = (write: Write | undefined, table: Told): boolean => !!write
  && ['failed', 'interrupted'].includes(write.status) && write.run_id !== table.run_id && endOf(write) > time(table.at)

/** What tested these rows by the contract they have. A check of both came after the write. */
function testOf(table: Told, check: Check | undefined): Tested | undefined {
  if (check) return { by: 'check', run: check.run_id, at: check.started_at, broken: wentOf(check.broken) }
  if (!table.contract.tested) return undefined
  return { by: 'write', run: table.run_id, at: table.at, broken: wentOf(table.contract.broken) }
}
/** Whether a freshness rule is broken by now for the time that went by alone. The rows were there
 * when the version was made, so none is fresh once the rule's time has passed since; a test after
 * that which still found one fresh knows of it for as long again, and no longer. */
function isStale({ at, contract }: Told, tested: Tested, now: number): boolean {
  if (contract.fresh_for_s == null) return false
  const span = contract.fresh_for_s * 1000
  const until = time(at) + span
  return now > (time(tested.at) > until ? time(tested.at) + span : until)
}

/** What is known of the rows by themselves, whatever was tried since. */
function ofRows(table: Told, check: Check | undefined, tested: Tested | undefined, now: number): Trust {
  if (table.contract.unreadable) return 'unreadable'
  if (!table.contract.count) return table.outside ? 'outside' : 'none'
  if (!tested) return table.outside ? 'outside' : 'unchecked'
  if (check?.status === 'failed') return 'broken'
  if (tested.broken.some(({ violations }) => violations === null)) return 'untested'
  if (isStale(table, tested, now)) return 'stale'
  return tested.broken.length ? 'warned' : 'kept'
}
const say = (trust: Trust, more: Partial<Judged> = {}): Judged => ({ trust, group: WORDS[trust][2], ...more })

/** `isTheirs`: a table of personal's that a tenant looks at, whose runs are personal's to tell of. */
export function trustOf(table: Told, known: Known, now: number, isTheirs = false): Judged {
  const { contract } = table
  if (isTheirs) return say(contract.count ? 'personal' : ofRows(table, undefined, undefined, now))
  if (typeof known === 'string') return say(contract.unreadable ? 'unreadable' : known)
  const write = newestOf(table, known)
  const check = known.checks[contract.checked_as ?? '']
  const tested = testOf(table, check)
  const rows = say(ofRows(table, check, tested, now), { lastWrite: write, tested })
  if (write?.status === 'running') return { ...rows, trust: 'writing' }
  return wentWrong(write, table) ? say(write?.refused ? 'refused' : 'failed', { lastWrite: write, tested }) : rows
}

export const trustIn = (fact: Fact, known: Known, now: number, isTheirs: boolean): Judged =>
  (fact.problem ? say('unread') : trustOf(fact, known, now, isTheirs))
