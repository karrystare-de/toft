// The jobs that read a whole table: its summary, and the check of its contract. Which one a table
// had last is in the page's memory, so a reader who leaves and comes back finds it; what it found
// is asked of the console again, which holds the last answers, and is nowhere else: no run history,
// no address and no storage of the browser has a value of it. A reload loses it.
import { computed, ref, shallowReactive, shallowRef, watch } from 'vue'
import { failureOf, get, inLevel, type Issue, post } from '../../api'
import { atOnce, saw, turn, useClaim } from '../../following'
import { notActive } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import type { Begun } from '../search/form'
import type { Answer } from './shapes'

export type Job = 'summary' | 'check'
/** What it read is in its answer (`version_id`, `checked_as`), to tell a result that is of rows or of
 * rules that the table has no longer. */
interface Started { id: string; at: string }
const started = shallowReactive(new Map<string, Started>())
/** For a test: a page that starts anew has started none. */
export const forgetJobs = (): void => started.clear()

export type OneJob = ReturnType<typeof useJob>
/** The last job of its kind that was started on a table, and how it goes while the page shows it.
 * `of`: what of the table the page shows; another page that shows the same gets the same job.
 * `over`: told when one that the page saw run has ended. */
export function useJob(level: () => string, table: () => string, job: Job, of: () => string | null | undefined, over: (how: Answer) => void = () => undefined) {
  const key = () => [level(), table(), job].join(' ')
  const kept = computed(() => started.get(key()))
  const now = shallowRef<Answer | null>(null)
  const refused = shallowRef<Issue | null>(null) // why it did not start, or why nothing is known of it
  const starting = ref(false)
  const running = computed(() => starting.value || (!!kept.value && !now.value?.ended))

  let ran = false
  useClaim(() => kept.value?.id)
  const { failure } = usePoll<Answer | null>({
    ask: async (signal) => (kept.value ? get<Answer>(inLevel(level(), 'lakes', 'answer', kept.value.id), {}, signal) : null),
    got: (answer) => {
      now.value = answer
      if (!answer) return
      if (answer.ended && ran) over(answer)
      if (answer.ended && kept.value) saw(kept.value.id)
      ran = !answer.ended
    },
    every: () => (kept.value && !now.value?.ended ? 1000 : null),
    turn: () => (kept.value && !now.value?.ended ? now.value ? turn() : atOnce() : undefined),
    key: () => kept.value?.id,
    own: 'all', // its card says both
  })
  watch(failure, (why) => {
    if (why?.code !== 'STARTED_NOT_FOUND') return // any other may pass: it is asked again
    started.delete(key())
    refused.value = why
  })

  async function start(): Promise<void> {
    if (running.value || cannot.value) return
    const [there, name, mine] = [level(), table(), key()]
    starting.value = true
    refused.value = null
    try {
      const { started: id } = await post<Begun>(inLevel(there, 'lakes', 'table', name, 'job', job), { once: crypto.randomUUID(), of: of() ?? '' })
      if (!id) return
      now.value = null
      ran = true
      started.set(mine, { id, at: new Date().toISOString() })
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

  /** Why it can't be started here. A tenant's job uses its own things alone, so none of its jobs
   * may take a table of Personal's. An archived tenant's own only reads, and goes on there, but it may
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
/** How a job ended, in a sentence. */
export function endOf(job: Job, { errors, verdicts, columns }: Answer): string {
  if (errors?.some(({ code }) => code === 'JOB_CANCELLED')) return `The ${job} was cancelled.`
  const broken = verdicts?.filter(({ passed }) => !passed).length
  if (broken !== undefined) return `The check has ended: ${broken ? `${broken} rule${broken === 1 ? ' is' : 's are'} not kept.` : 'every rule is kept.'}`
  return columns ? 'The summary is there.' : `The ${job} did not end well.`
}
