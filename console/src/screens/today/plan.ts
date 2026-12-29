// The plan's lines on the page: what tells one from another whatever comes before it, and what a tick
// of it does besides.
import { number } from '../../text'
import type { PlanLine } from './shapes'

export const wordsOf = ({ says }: Pick<PlanLine, 'says'>): string => says.map(({ text }) => text).join('')

/** What tells a line of the plan as it stands now from every other one: two may say the same. */
export const standing = ({ line, key }: Pick<PlanLine, 'line' | 'key'>): string => `${line} ${key}`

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

/** Whether its words lead to the task: else its pill does. */
export const leads = ({ says }: Pick<PlanLine, 'says'>, task: string): boolean => says.some(({ to }) => to?.id === task)

const isOver = ({ status }: { status: string }) => status === 'done' || status === 'dropped'
/** Why the line can't be ticked now: what the tick would mark done is not known. */
export const unknown = ({ ticked, tasks }: PlanLine): string | null =>
  (tasks === null && !ticked ? 'What its task is at is not known now, so it can’t be ticked here.' : null)
/** Why a tick of the line leaves the tasks that it links to as they are; '' when it leaves none open. */
export function alone({ ticked, closes, more, tasks, links, alike }: PlanLine): string {
  if (ticked || closes || tasks === null) return ''
  const open = tasks.filter((task) => !isOver(task))
  if (!open.length) return ''
  if (links > 1) return `It links to ${number(links)} tasks: the tick is for the line alone.`
  if (alike) return `${number(alike)} open tasks are called so: the tick is for the line alone.`
  return more ? 'It says more than shows here: the tick is for the line alone.' : 'The task is read-only here: the tick is for the line alone.'
}
