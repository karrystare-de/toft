// A run that Today started, followed until its end, wherever its reader is by then. When it went well
// and a task was about it that is still to do, its notice offers to mark that task done: nothing is ticked
// by itself.
import type { Router } from 'vue-router'
import { type Failure, failureOf, get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import { awayFrom, failedFrom, namesNothing, nextAct, show, tell, tellFailure, tellNotDone } from '../../notices'
import { statusLabel } from '../../status'
import { visible } from '../../text'
import { shortId } from '../runs/again'
import type { Started } from '../search/form'
import { failureIn, follow } from '../search/started'
import { isClosed, type Task, titleOf } from '../tasks/tasks'

interface Of { type: string; name: string; task?: Task }
interface Then {
  router: Router
  /** Told when history has the run, and when it ended. */
  went: () => void
  finish: (task: Task, refused: (failure: Failure) => void) => unknown
}
/** Whether the task is still to do. When nobody can say now, that is for its reader to know. */
async function isToDo(level: string, { id }: Task): Promise<boolean> {
  try {
    const now = await get<Task & { archived: boolean }>(inLevel(level, 'tasks', id))
    return !isClosed(now) && !now.archived
  } catch (error) {
    return failureOf(error).code !== 'ARTIFACT_NOT_FOUND'
  }
}
export async function sayEnd(level: string, startedId: string, { type, name, task }: Of, { router, went, finish }: Then): Promise<void> {
  const called = `The ${type} ${visible(name)}`
  const its = (end: string) => namesNothing(`a ${type} ${end}`)
  tell(`${called} is started.`, { on: awayFrom(level, its('is started.')) })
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
  const open = run ? nextAct('Open its run', () => router.push(pageIn(level, 'runs', run))) : undefined
  const failure = failureIn(now)
  if (failure) return tellFailure({ code: failure.code, message: `${called} failed: ${failure.message}`, hint: failure.hint }, open, failedFrom(level, its('failed.')))
  if (status !== 'success') return show({ text: `${called} ended: ${statusLabel(status)}.`, hint: run ? `Run ${shortId(run)} says what it left out.` : null, act: open, warnings, stays: true, on: awayFrom(level, its('ended, but not all of it was done.'), run ? 'Its run says what it left out.' : null) })
  if (!task || !await isToDo(level, task)) return tell(`${called} ran well.`, { act: open, warnings, on: awayFrom(level, its('ran well.')) })
  const title = titleOf(task)
  const offer = nextAct('Mark it done', () => finish(task, (failure) => tellNotDone(level, failure, `“${title}”`, 'marked done', { not: `“${title}” is not marked done`, act: offer })))
  show({ text: `${called} ran well. Is “${title}” done?`, hint: 'Its task stays open until you say so.', act: offer, warnings, stays: true, on: awayFrom(level, its('ran well. Is its task done?')) })
}
