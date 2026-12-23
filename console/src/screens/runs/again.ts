// What a run is made again with, and what becomes of it once it was started.
import { computed, onBeforeUnmount, ref } from 'vue'
import type { Router } from 'vue-router'
import { failureOf, get, inLevel, post } from '../../api'
import { pageIn } from '../../levels'
import { changed, tell, tellFailure } from '../../notices'
import type { Started } from '../search/form'
import type { Saved } from './shapes'

const [AGAIN, SLOWER, SLOWEST] = [300, 1.3, 5000] // ms: a call may wait long before it runs
/** `01K0ABCDEF…`: the start of a run's id, which stands for it. */
export const shortId = (id: string): string => (id.length > 10 ? `${id.slice(0, 10)}…` : id)

const REST = 700 // ms: the second click of two comes after the first was answered
/** The run whose call is being made again (`RerunRun`), one at a time: `busy` says why no other. */
export function useRerun() {
  const of = ref<string | null>(null)
  const resting = ref(false)
  let rest: number | undefined
  onBeforeUnmount(() => clearTimeout(rest))
  const busy = computed(() => (of.value || resting.value ? 'It is being started' : null))
  const start = (runId: string): void => { if (!busy.value) of.value = runId }
  function done(): void {
    of.value = null
    resting.value = true
    rest = window.setTimeout(() => { resting.value = false }, REST)
  }
  return { of, busy, start, done }
}

/** Say which run a call that was started became, as soon as history has it, or why it became
 * none. Nobody waits for it: it goes on when the reader leaves the page. */
export async function sayRun(level: string, startedId: string, operation: string, router: Router): Promise<void> {
  for (let wait = AGAIN; ; wait = Math.min(wait * SLOWER, SLOWEST)) {
    let now: Started
    try {
      now = await get<Started>(inLevel(level, 'started', startedId))
    } catch (error) {
      return tellFailure(failureOf(error))
    }
    const { run_id: run } = now
    const act = run ? { label: 'Open', run: () => router.push(pageIn(level, 'runs', run)) } : undefined
    const [error] = now.errors ?? []
    if (now.ended && error) return tellFailure({ ...error, message: `The re-run of ${operation} failed: ${error.message}` }, act)
    if (run) return tell(`Re-run of ${operation} started as run ${shortId(run)} (runs.rerun).`, { act, hint: newParams(now) })
    if (now.ended) return tell(`Re-run of ${operation} ended (runs.rerun).`, { hint: newParams(now) })
    await new Promise((later) => setTimeout(later, wait))
  }
}
/** That the operation has gained a param since, whose default was taken. */
const newParams = ({ warnings }: Started): string | null =>
  warnings.find(({ code }) => code === 'PARAMS_ADDED')?.message ?? null

/** Say that a preset was saved, with an Undo that archives it. */
export function saidSaved(level: string, { name, id }: Saved, then: () => unknown = () => undefined): void {
  changed(`Saved the preset ${name} (runs.preset_save).`,
    () => post(inLevel(level, 'artifacts', id, 'status'), { status: 'archived' }).finally(then))
}

/** What a preset of this call is called until its owner says otherwise: `storage_list_raw`. */
export function nameFor(operation: string, about: string | null): string {
  const on = about && /^[\w.:/-]{1,40}$/.test(about) ? `_${about}` : ''
  const plain = `${operation}${on}`.toLowerCase().replace(/[^a-z0-9]+/g, '_')
  return plain.replace(/^_+|_+$/g, '').slice(0, 60)
}

const DROPPED = /<redacted>|<connection string>|^<[1-9]\d* (values?|not recorded)>$/
/** Whether a param of a run, as history shows it, holds the mark of what it did not keep. */
export function isDropped(value: unknown): boolean {
  if (typeof value === 'string') return DROPPED.test(value)
  return typeof value === 'object' && value !== null && Object.values(value).some(isDropped)
}
