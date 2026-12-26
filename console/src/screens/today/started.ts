// A run that Today started, followed until its end, wherever its reader is by then. When it went well
// and a task was about it, its notice offers to mark that task done: nothing is ticked by itself.
import type { Router } from 'vue-router'
import { failureOf } from '../../api'
import { pageIn } from '../../levels'
import { show, tell, tellFailure } from '../../notices'
import { statusLabel } from '../../status'
import { visible } from '../../text'
import { shortId } from '../runs/again'
import type { Started } from '../search/form'
import { failureIn, follow } from '../search/started'
import { type Task, titleOf } from '../tasks/tasks'

interface Of { type: string; name: string; task?: Task }
interface Then {
  router: Router
  /** Told when history has the run, and when it ended. */
  went: () => void
  finish: (task: Task) => unknown
}
export async function sayEnd(level: string, startedId: string, { type, name, task }: Of, { router, went, finish }: Then): Promise<void> {
  const called = `The ${type} ${visible(name)}`
  tell(`${called} is started.`)
  let known = false
  let now: Started
  try {
    now = await follow(level, startedId, ({ ended }) => ended, ({ run_id }) => {
      if (run_id && !known) went()
      known ||= !!run_id
    })
  } catch (error) {
    return tellFailure(failureOf(error))
  } finally {
    went()
  }
  const { run_id: run, status = 'success', warnings } = now
  const open = run ? { label: 'Open its run', run: () => router.push(pageIn(level, 'runs', run)) } : undefined
  const failure = failureIn(now)
  if (failure) return tellFailure({ code: failure.code, message: `${called} failed: ${failure.message}`, hint: failure.hint }, open)
  if (status !== 'success') return show({ text: `${called} ended: ${statusLabel(status)}.`, hint: run ? `Run ${shortId(run)} says what it left out.` : null, act: open, warnings, stays: true })
  if (!task) return tell(`${called} ran well.`, { act: open, warnings })
  show({ text: `${called} ran well. Is “${titleOf(task)}” done?`, hint: 'Its task stays open until you say so.', act: { label: 'Mark it done', run: () => finish(task) }, warnings, stays: true })
}
