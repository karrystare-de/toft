// The jobs that read a whole table: its summary, and the check of its contract. Which one a table
// had last is in the page's memory, so a reader who leaves and comes back finds it; what it found
// is asked of the console again, which holds the last answers, and is nowhere else: no run history,
// no address and no storage of the browser has a value of it. A reload loses it.
import { computed, ref, shallowReactive, shallowRef, watch } from 'vue'
import { failureOf, get, inLevel, type Issue, post } from '../../api'
import { notActive } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import type { Begun } from '../search/form'
import type { Answer } from './shapes'

export type Job = 'summary' | 'check'
/** `of`: what it was started on (a contract at a version), and `written`: when the version that the
 * page showed was made, to tell a result that is of something else. */
interface Started { id: string; of: string; written: string | null; at: string }
/** Whether a version made at `written` is another than the job read, though it has the same number:
 * after a restore of the level, numbers come again. The one it read was made before the job was
 * started, and not before the one that the page showed then. */
export const isAnother = (job: Started | undefined, written: string | null): boolean => !!job && !!written
  && (Date.parse(written) > Date.parse(job.at) || (!!job.written && Date.parse(written) < Date.parse(job.written)))
const started = shallowReactive(new Map<string, Started>())
/** For a test: a page that starts anew has started none. */
export const forgetJobs = (): void => started.clear()

export type OneJob = ReturnType<typeof useJob>
/** The last job of its kind that was started on a table, and how it goes while the page shows it. */
export function useJob(level: () => string, table: () => string, job: Job) {
  const key = () => [level(), table(), job].join(' ')
  const kept = computed(() => started.get(key()))
  const now = shallowRef<Answer | null>(null)
  const refused = shallowRef<Issue | null>(null) // why it did not start, or why nothing is known of it
  const starting = ref(false)
  const running = computed(() => starting.value || (!!kept.value && !now.value?.ended))

  const { failure } = usePoll<Answer | null>({
    ask: async (signal) => (kept.value ? get<Answer>(inLevel(level(), 'lakes', 'answer', kept.value.id), {}, signal) : null),
    got: (answer) => { now.value = answer },
    every: () => (kept.value && !now.value?.ended ? 1000 : null),
    key: () => kept.value?.id,
    own: 'all', // its card says both
  })
  watch(failure, (why) => {
    if (why?.code !== 'STARTED_NOT_FOUND') return // any other may pass: it is asked again
    started.delete(key())
    refused.value = why
  })

  async function start(of: string, written: string | null): Promise<void> {
    if (running.value || cannot.value) return
    const [there, name, mine] = [level(), table(), key()]
    starting.value = true
    refused.value = null
    try {
      const { started: id } = await post<Begun>(inLevel(there, 'lakes', 'table', name, 'job', job), { once: crypto.randomUUID() })
      if (!id) return
      now.value = null
      started.set(mine, { id, of, written, at: new Date().toISOString() })
    } catch (error) {
      refused.value = failureOf(error)
    } finally {
      starting.value = false
    }
  }
  async function cancel(): Promise<void> {
    const run = now.value?.run_id
    if (run && await attempt(() => post(inLevel(level(), 'runs', run, 'cancel')))) tell('Cancelled it: it only read, so nothing changed.')
  }

  /** Why it can't be started here. A job runs in a runtime of the level it reads, and a tenant
   * takes none of Personal's. An archived tenant's own only reads, and goes on there, but it may
   * need a runtime that nothing there makes. Elsewhere it makes one. */
  const theirs = () => level() !== 'personal' && table().startsWith('personal:')
  const lacks = shallowRef<Issue | null>(null)
  usePoll({
    ask: async (signal) => (notActive(level()) && !theirs() ? (await get<{ refused: Issue | null }>(inLevel(level(), 'lakes', 'table', table(), 'job', job), {}, signal)).refused : null),
    got: (answer) => { lacks.value = answer },
    every: () => null,
    whenShown: true,
  })
  const cannot = computed(() =>
    (theirs() ? 'A job that reads Personal’s runs in Personal: open it there' : lacks.value ? `${lacks.value.message} (${lacks.value.hint})` : null))
  return { now, kept, running, refused, cannot, start, cancel }
}
