// The plan's lines on the page: what tells one from another whatever comes before it, and what a tick
// of it does besides.
import type { PlanLine } from './shapes'

export const wordsOf = ({ says }: Pick<PlanLine, 'says'>): string => says.map(({ text }) => text).join('')

/** Each line by what it says, and by which of those that say the same: neither a tick nor a line that is
 * added above it makes it another one, so the focus stays with it. */
export function known(plan: readonly PlanLine[]): [id: string, line: PlanLine][] {
  const seen = new Map<string, number>()
  return plan.map((line) => {
    const words = `${line.deep} ${wordsOf(line)}`
    const nth = seen.get(words) ?? 0
    seen.set(words, nth + 1)
    return [`${words} ${nth}`, line]
  })
}

/** The line that says nothing but the task: a tick of either is a tick of both. */
export const lineOf = (plan: readonly PlanLine[], task: string): PlanLine | undefined =>
  plan.find((line) => !line.ticked && line.closes === task && line.says.every(({ text, to }) => to?.id === task || !text.trim()))

const isOver = ({ status }: { status: string }) => status === 'done' || status === 'dropped'
/** Why a tick of the line leaves the tasks that it links to as they are; '' when it leaves none open. */
export function alone({ ticked, closes, more, tasks }: PlanLine): string {
  if (ticked || closes) return ''
  if (tasks === null) return 'What its tasks are at is not known now: the tick is for the line alone.'
  const open = tasks.filter((task) => !isOver(task))
  if (!open.length) return ''
  if (tasks.length > 1) return `It links to ${tasks.length} tasks: the tick is for the line alone.`
  return more ? 'It says more than shows here: the tick is for the line alone.' : 'The task is read-only here: the tick is for the line alone.'
}
