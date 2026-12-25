// A run that this page started, until it has ended and for as long as the reader may come back to the
// page. The answer of a dry run holds rows: it is in the memory of this page alone, as the console is
// told to forget it once the page has it, or when the browser's page goes.
import { shallowRef } from 'vue'
import { failureOf, get, inLevel, sayLast } from '../../api'
import { atOnce, saw, turn, useClaim } from '../../following'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import { awaited } from '../search/started'
import type { Answer, Run } from './shapes'
import { isRunning } from './words'

export interface Mine { started: string; dry: boolean; rev: number; at: string; answer: Answer | null }

/** The run, how to begin one, and why the console tells no more of it. `went`: told when more is known of it: which run it is, or that it ended. */
export function useMine(level: () => string, went: () => void) {
  const mine = shallowRef<Mine | null>(null)
  useKept('the run this page started', mine, true)
  const callOf = ({ started }: Mine) => inLevel(level(), 'started', started)

  useClaim(() => mine.value?.started)
  const { failure } = usePoll<{ of: Mine; answer: Answer } | null>({
    ask: async (signal) => {
      const of = mine.value
      if (!of || of.answer?.ended) return null
      try {
        return { of, answer: await get<Answer>(inLevel(level(), 'pipelines', 'answer', of.started), {}, signal) }
      } catch (error) {
        if (failureOf(error).code !== 'STARTED_NOT_FOUND') throw error
        // the console forgot it: what there is of the run is in the lists
        if (mine.value?.started === of.started) mine.value = null
        return null
      }
    },
    got: (said) => {
      if (!said || mine.value?.started !== said.of.started) return
      const { of, answer } = said
      mine.value = { ...of, answer }
      if (answer.ended) {
        awaited.delete(callOf(of))
        sayLast(`${callOf(of)}/left`, {})
        saw(of.started)
      }
      if (answer.ended || answer.run_id !== (of.answer?.run_id ?? null)) went()
    },
    every: () => (mine.value && !mine.value.answer?.ended ? 1000 : null),
    turn: () => (mine.value && !mine.value.answer?.ended ? mine.value.answer ? turn() : atOnce() : undefined),
    soon: () => true,
    key: () => mine.value?.started,
    own: 'all', // the run's warnings stand with how it went
  })
  function begin(started: string, dry: boolean, rev: number): void {
    const now: Mine = { started, dry, rev, at: new Date().toISOString(), answer: null }
    mine.value = now
    awaited.add(callOf(now))
  }
  return { mine, begin, failure }
}
/** Whether the list of runs was asked since the run ended, is `asking`, or can't be asked (`lost`). */
export type Listing = 'asked' | 'asking' | 'lost'
/** That run as the list of runs would have it. What a real one did the run index knows, whatever became
 * of its process: a job that was stopped or killed answers with no steps, though it wrote tables. The
 * answer adds what it alone has: the steps of a dry run, and the columns of each. */
export function runOf({ dry, rev, at, answer }: Mine, listed: Run | undefined, listing: Listing): Run {
  const run: Run = listed ?? {
    run_id: answer?.run_id ?? '', rev, status: 'running', started_at: at, finished_at: null, opened_by: 'console', notebook: null, steps: [], writes: [], error: null, dry_run: dry,
  }
  if (!answer?.ended || (listing === 'asking' && !dry && !answer.steps)) return run
  const status = listed && !isRunning(listed) ? listed.status : answer.status ?? 'failed'
  const ended = { ...run, status, error: answer.errors?.[0] ?? run.error }
  if (dry) return { ...ended, steps: answer.steps, writes: null }
  // it is in the index as soon as it is known which pipeline it is of: before that nothing ran
  if (listing === 'asked' && !listed) return { ...ended, steps: answer.steps ?? [], writes: answer.writes ?? [], refused: !answer.steps }
  const known = listing === 'asked' ? listed : undefined
  const writes = fuller(answer.writes, listed?.writes)
  return { ...ended, steps: fuller(answer.steps, known?.steps), writes: writes?.length || answer.writes || known ? writes : null }
}
/** The one that tells of more: the index may be behind what the run says, and the run may say nothing. */
const fuller = <T>(answered: T[] | null, kept: T[] | null | undefined): T[] | null =>
  ((kept?.length ?? -1) > (answered?.length ?? -1) ? kept ?? null : answered)
