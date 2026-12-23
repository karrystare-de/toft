// How far a table's rows can be trusted, made of three things: its newest version and whether that
// was tested, the last write that was meant, and the last check of its contract as it is now.
import type { Fact, Last, Promised, Write, Written } from './shapes'

export type Trust =
  | 'writing' | 'refused' | 'failed' | 'broken' | 'outside' | 'unchecked' | 'kept' | 'none' | 'unreadable' | 'unread'
/** What a list shows by: each table is in one of these. */
export type Group = 'look' | 'kept' | 'none'

const WORDS: Record<Trust, [label: string, look: string]> = {
  writing: ['being written', 'is-running'],
  refused: ['last write refused', 'is-failed'],
  failed: ['last write failed', 'is-failed'],
  broken: ['check failed', 'is-failed'],
  outside: ['written outside toft', 'is-partial'],
  unchecked: ['not checked yet', 'is-partial'],
  kept: ['contract kept', 'is-success'],
  none: ['no contract', ''],
  unreadable: ['contract can’t be read', 'is-failed'],
  unread: ['can’t be read', 'is-failed'],
}
export const labelOf = (trust: Trust): string => WORDS[trust][0]
export const lookOf = (trust: Trust): string => WORDS[trust][1]

type Known = Pick<Written, 'at' | 'outside'> & { contract: Promised }
export function trustOf(table: Known, write: Write | undefined, checks: Last['checks']): Trust {
  if (write?.status === 'running') return 'writing'
  // one that ended badly after the newest version was written: that one is not what was meant
  if (write && ['failed', 'interrupted'].includes(write.status) && isAfter(write.started_at, table.at)) {
    return write.refused ? 'refused' : 'failed'
  }
  const { contract } = table
  if (contract.unreadable) return 'unreadable'
  if (!contract.count) return table.outside ? 'outside' : 'none'
  const check = checks[contract.checked_as ?? '']
  if (check?.status === 'failed') return 'broken'
  if (contract.tested || check?.status === 'success') return 'kept'
  return table.outside ? 'outside' : 'unchecked'
}
const isAfter = (began: string, at: string | null): boolean => !at || new Date(began) > new Date(at)

export const trustIn = (fact: Fact, last: Last | null): Trust =>
  (fact.problem ? 'unread' : trustOf(fact, last?.writes[fact.table], last?.checks ?? {}))

export function groupOf(trust: Trust, rules: number | undefined): Group {
  if (trust === 'kept' || trust === 'none') return trust
  if (trust === 'writing') return rules ? 'kept' : 'none'
  return 'look'
}
