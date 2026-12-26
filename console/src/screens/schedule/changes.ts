// What the schedule's page changes: each a run of its own, one at a time, with its Undo.
import type { Router } from 'vue-router'
import { inLevel, post } from '../../api'
import type { Change } from '../../changes'
import { attempt, changed, tell } from '../../notices'
import { visible } from '../../text'
import { openIn } from '../artifacts/address'
import { unmake } from '../documents/changes'
import { madeNow } from '../documents/fresh'
import { titleOf } from '../tasks/tasks'
import type { Told } from '../../undos'
import type { Changed, Entry } from './shapes'

export const quoted = (one: { id: string; title: string }): string => `“${titleOf(one)}”`
/** What is said where its reader picks one day of it, or every one. */
export const saidOfSeries = (one: { id: string; title: string; repeats: string | null }): string => (one.repeats ? `${quoted(one)} repeats ${one.repeats}.` : `${quoted(one)} repeats no more: it is on this day and on others.`)
/** Which ones of a series a change is of: the day that is named, or every one. */
export interface Which { on?: string; every?: boolean }
export type Scope = 'one' | 'every'

/** What the server adds to a change, as a sentence: what the clocks make of it, a day that stays as it was. */
export const sentence = (note: string): string => `${note.charAt(0).toUpperCase()}${note.slice(1)}.`
const also = ({ notes = [], stays = [] }: Changed) => [...notes, ...stays].map((note) => ` ${sentence(visible(note))}`).join('')
export const saidOfChange = (answer: Changed): string => `Changed ${quoted(answer)}: ${answer.when} (schedule.update).${also(answer)}`
export const saidOfNew = (answer: Changed): string => `Added ${quoted(answer)}: ${answer.when} (schedule.create).${also(answer)}`

export const remove = (change: Change, one: { id: string; title: string; edit: string }, which: Which, day: string): Promise<boolean> =>
  change<Changed>(['schedule', one.id, 'remove'], { ...which, seen: one.edit }, () => `Removed ${quoted(one)}${which.on && !which.every ? ` on ${day}` : ''} (schedule.remove).`)
export const putBack = (change: Change, one: { id: string; title: string }, on: string, day: string): Promise<boolean> =>
  change<Changed>(['schedule', one.id, 'put-back'], { on }, () => `${day} of ${quoted(one)} is as the others again (schedule.put_back).`)

/** Open the address an entry is joined at, in a tab that knows nothing of the console. The server gives
 * none but those of the web; no other one is ever opened. */
export function joinAt(address: string | null): void {
  if (address && /^https?:\/\//i.test(address)) window.open(address, '_blank', 'noopener,noreferrer')
  else tell('There is no web address to open.')
}

interface Made extends Told { document: string; title: string; made: boolean }
/** Open the notes of that day, or make them first; `then` shows what there is. */
export async function openNotes(level: string, one: Pick<Entry, 'id' | 'document'> & { on: string | null }, router: Router, then: () => unknown): Promise<void> {
  const to = (id: string) => router.push(openIn(level, { id, type: 'document', kind: 'meeting notes' }))
  if (one.document) return void await to(one.document)
  let done: Made | undefined
  if (!await attempt(async () => (done = await post<Made>(inLevel(level, 'schedule', one.id, 'notes'), one.on ? { on: one.on } : {})))) return void then()
  if (!done) return
  if (done.made) {
    madeNow(done.document)
    changed(`Made “${visible(done.title)}” (schedule.notes).`, unmake(done, level, done.document, then))
  }
  await to(done.document)
}
