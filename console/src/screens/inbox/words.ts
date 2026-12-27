// What Quick capture and the Inbox say.
import { shortDay } from '../../days'
import { labelOf } from '../../levels'
import { visible } from '../../text'
import { midnight } from '../../time'
import type { Read } from '../tasks/tasks'
import { inboxOf, type Kind } from './capturing'
import type { Captured } from './shapes'

export const HINTS: Record<Kind, string> = {
  note: 'A thought, a finding, a line to keep…', task: 'Ask the DBA about the lock fri !high #oracle', idea: 'What if…', link: 'https://',
  file: 'What it is, in a few words. It can stay empty.', log: 'What just happened. The time is put in front.',
}
const ONLY_TEXT = 'Only the text is needed. Sort it in the Inbox later.'
export const FOOT: Record<Kind, string> = {
  note: ONLY_TEXT, idea: ONLY_TEXT, link: 'The address is kept as it is, and nothing is read from it. Sort it in the Inbox later.',
  task: 'A day, !high and #tags at the end of the first line are read. The rest can wait for the Inbox.',
  file: 'It is kept once, in the Library, and waits in the Inbox to be sorted.',
  log: 'Nothing to sort: it goes to the end of the Log section of today’s daily log.',
}

const SHORT = 60 // characters of a title in a notice
const shortly = (text: string) => visible(text.length > SHORT ? `${text.slice(0, SHORT - 2).trimEnd()}…` : text)
const A: Record<Kind, string> = { note: 'a note', task: 'a task', idea: 'an idea', link: 'a link', file: 'a file', log: 'a line' }
/** What was done, for the notice. `text`: the line that went to the log. */
export function captured({ kind, name, due, at }: Captured, level: string, text: string): string {
  if (kind === 'log') return `Added to today’s log of ${visible(labelOf(level))}: ${at ?? ''} ${shortly(text.split('\n')[0] ?? '')}`
  return `Captured to ${inboxOf(level)}, as ${A[kind]}: ${shortly(name)}${due ? ` (due ${shortDay(due, midnight())})` : ''}`
}

/** Of a day and a priority that a line ends in and that stay in its title, as it is no task. */
export function stayWords(left: readonly Read[]): string | null {
  if (!left.length) return null
  const words = left.map((one) => `“${visible(one.words)}”`).join(' and ')
  if (left.length > 1) return `${words} stay in the title: only a task has a day or a priority.`
  return `${words} stays in the title: only a task has a ${left[0]?.what === 'day' ? 'day' : 'priority'}.`
}
