// A run that this page started, until it has ended and for as long as the reader may come back to the
// page. The answer of a dry run holds rows: it is in the memory of this page alone, as the console is
// told to forget it once the page has it, or when the browser's page goes.
import { shallowRef } from 'vue'
import { failureOf, get, inLevel, sayLast } from '../../api'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import { awaited } from '../search/started'
import type { Answer, Run } from './shapes'

export interface Mine { started: string; dry: boolean; rev: number; at: string; answer: Answer | null }

/** The run, how to begin one, and why the console tells no more of it. `went`: told when more is known of it: which run it is, or that it ended. */
export function useMine(level: () => string, went: () => void) {
  const mine = shallowRef<Mine | null>(null)
  useKept('the run this page started', mine, true)
  const callOf = ({ started }: Mine) => inLevel(level(), 'started', started)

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
      }
      if (answer.ended || answer.run_id !== (of.answer?.run_id ?? null)) went()
    },
    every: () => (mine.value && !mine.value.answer?.ended ? 700 : null),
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
/** That run as the list of runs would have it: until it is there, or has its steps, which the list
 * never has of a dry one. */
export function runOf({ dry, rev, at, answer }: Mine, listed: Run | undefined): Run {
  const run: Run = listed ?? {
    run_id: answer?.run_id ?? '', rev, status: 'running', started_at: at, finished_at: null, opened_by: 'console', notebook: null, steps: [], writes: [], error: null, dry_run: dry,
  }
  if (!answer?.ended) return run
  const [error] = answer.errors ?? []
  return { ...run, rev, status: answer.status ?? 'failed', error: error ?? null, steps: answer.steps, writes: dry ? null : answer.writes }
}
