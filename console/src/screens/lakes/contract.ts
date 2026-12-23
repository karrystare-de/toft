// A change of a table's contract that no form asks for: Clear, and the Undo of either.
import { Failure, inLevel, post } from '../../api'
import type { Begun, Started } from '../search/form'
import { follow } from '../search/started'

/** `replaces`: the id of the contract that was seen, or '' for none: another one is never lost. */
type Change = { replaces: string } & ({ clear: true } | { rules: string })
/** Do it as a run of the level, and wait for its end: a write of the table goes first. */
export async function setContract(level: string, table: string, change: Change): Promise<Started> {
  const body = { ...change, once: crypto.randomUUID() }
  const { started } = await post<Begun>(inLevel(level, 'lakes', 'table', table, 'contract'), body)
  const now = await follow(level, started ?? '', ({ ended }) => ended)
  const [error] = now.errors ?? []
  if (error) throw new Failure(error)
  return now
}
