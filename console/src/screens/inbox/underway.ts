// What was sent from quick capture (screen 3) and is not captured yet. The box has given it away, as it
// was, so that the next thought has the box to itself: they go to the server one after the other, each a
// draft of its own until it is captured, and outlive the box.
//
// Each has a word of its own (`once`), by which the console finds the capture of a request whose answer
// never came. So one is sent again by itself for as long as nobody says how it went, and is never there
// twice. One that is refused goes back into the box, or waits beside it when something else is typed
// there by then. What another page sent, and was closed before it was captured (`left`), is here too.
import { shallowReactive } from 'vue'
import { type Failure, failureOf, inLevel, type Issue, post, warningsIn } from '../../api'
import { useInTurn } from '../../changes'
import { draftOf, forgetDraft, type Keeper, type NowTyped, savedUndo, savesOf, settle, type Typing } from '../../drafts'
import { pageIn } from '../../levels'
import { asItIs, type Place } from '../../looking'
import { attempt, awayFrom, changed, tell, tellFailure, whyIn } from '../../notices'
import { inTime, isNotRun, pauseAfter } from '../../sending'
import { visible } from '../../text'
import { inPage, takenBack, type Told } from '../../undos'
import { askBeforeLosing } from '../../unsaved'
import { openIn } from '../artifacts/address'
import { sendFile } from '../library/sending'
import { boxOf, capturing, type Capturing, inboxOf, type Kind, placeOf, SAVE, type Taken, taken } from './capturing'
import type { Captured } from './shapes'
import { captured } from './words'

/** What is sent, beside a file. */
interface Body { text: string; kind?: Kind; keep?: string[]; about?: string; read_on?: string }
export interface Sent {
  /** The word it is found again by, and what its draft is of. */
  readonly id: string
  readonly level: string
  /** The box it was typed in, and what that has when it goes back. */
  readonly from: Capturing
  readonly typing: Typing
  readonly body: Body
  /** Open a page, from what is said of it. */
  readonly open: (to: Place) => unknown
  file: Taken | null
  /** `waits`: for the one before it. `again`: it is not known to be captured, for the reason that `why`
   * says, and is sent again by itself. `aside`: it was never sent, and left the box to another text.
   * `left`: from a page that is gone. `over`: it is none of these. */
  state: 'waits' | 'sent' | 'again' | 'refused' | 'aside' | 'left' | 'over'
  why: Issue | null
  /** Bytes of its file that were sent. */
  gone: number
}

const OF = 'sent:'
const all = shallowReactive(new Map<string, Sent>())
const own = new Set<string>() // every one that this page knows or knew
askBeforeLosing(() => [...all.values()].some(({ file }) => file))
/** Why the last text of a box is in it again, by the box. */
export const refusals = shallowReactive(new Map<string, Issue>())

/** Those of a level, the first sent first. */
export const sentIn = (level: string): Sent[] => [...all.values()].filter((one) => one.level === level)
/** Whether it will be captured without its reader. */
export const isUnderWay = ({ state }: Sent): boolean => state === 'waits' || state === 'sent' || state === 'again'

const placeIn = (level: string, id: string) => ({ level, save: SAVE, of: OF + id, name: 'a capture' })
const keeperOf = ({ level, id }: Sent): Keeper => draftOf(placeIn(level, id))
function begin(one: Omit<Sent, 'state' | 'why' | 'gone'>, state: Sent['state']): Sent {
  const now = shallowReactive<Sent>({ ...one, state, why: null, gone: 0 })
  own.add(one.id)
  all.set(one.id, now)
  return now
}
function end(one: Sent): void {
  one.state = 'over'
  all.delete(one.id)
  const keeper = keeperOf(one)
  if (keeper.state.text) settle(keeper) // also of one that another page's request captured: it is told again
  keeper.leave()
  forgetDraft(placeIn(one.level, one.id))
}

export type What = Pick<Sent, 'from' | 'typing' | 'body' | 'file' | 'open'>
/** Take it from its box, to be a draft of its own; `soon`: it stays that for longer than a moment. */
function hold(what: What, state: Sent['state'], soon: boolean): Sent {
  const { from, typing, body: { text, kind, read_on }, file } = what
  const one = begin({ id: crypto.randomUUID(), level: from.level, ...what }, state)
  const keeper = keeperOf(one)
  keeper.shows('a capture')
  if (text) {
    // as what it is sent, for a page that finds it: but a file is on this page alone
    const { keep, about } = typing.texts
    const more = { keep, about, kind: file ? undefined : kind, read_on }
    keeper.typed({ texts: { text, ...Object.fromEntries(Object.entries(more).filter((one): one is [string, string | string[]] => !!one[1])) }, was: {} })
    if (soon) keeper.hurry()
  }
  return one
}
/** Send it, after those that were sent before it. `confirm`: a file that is large, all the same. */
export function send(what: What, confirm = false): Sent {
  const one = hold(what, 'waits', sentIn(what.from.level).some(isUnderWay))
  void go(one, confirm)
  return one
}
/** Have it wait below its box, where another text begins. */
export const setAside = (what: What): void => void hold(what, 'aside', true)

const turns = new Map<string, ReturnType<typeof useInTurn>>()
function inTurn(level: string, work: () => Promise<void>): Promise<void> {
  const turn = turns.get(level) ?? useInTurn()
  turns.set(level, turn)
  return turn(work)
}
/** Send it until somebody says how that went. */
export function go(one: Sent, confirm = false): Promise<void> {
  Object.assign(one, { state: 'waits', why: null })
  return inTurn(one.level, async () => {
    one.state = 'sent'
    for (let tries = 1; own.has(one.id); tries += 1) {
      const saves = savesOf(keeperOf(one), OF + one.id)
      try {
        const answer = await ask(one, saves?.draft, confirm)
        const isThere = !!one.file && !answer.added && !answer.already
        void saves?.over(!isThere)
        return isThere ? inLibrary(one, answer) : done(one, answer)
      } catch (error) {
        const failure = failureOf(error)
        void saves?.over(false)
        if (!isNotRun(failure)) return refused(one, failure)
        waitsLonger(one, failure, tries === 1)
      }
      await new Promise((then) => { window.setTimeout(then, pauseAfter(tries)) })
    }
  })
}
type Answer = Captured & Told & { warnings?: Issue[] }
function ask(one: Sent, draft: object | undefined, confirm: boolean): Promise<Answer> {
  const { body, file, level, id } = one
  if (!file) {
    return inTime((signal) => post<Answer>(inLevel(level, 'inbox', 'capture'), { ...body, once: id, draft }, { signal }), (why) => waitsLonger(one, why, true))
  }
  const said = { name: file.name.trim() || file.file.name, text: body.text || undefined, draft, about: body.about, once: id, confirm: confirm || undefined }
  return sendFile<Answer>(level, file.file, said, (gone) => { one.gone = gone }, ['inbox', 'file']).answer
}

const isShown = (one: Sent) => capturing.value?.level === one.level
const begins = ({ body, file }: Sent) => `“${visible(file?.name ?? body.text.split('\n')[0] ?? '')}”`
const AGAIN = 'It is sent again until it is there.'
function waitsLonger(one: Sent, why: Failure, isFirst: boolean): void {
  Object.assign(one, { state: 'again', why })
  if (!isFirst || isShown(one)) return
  tellFailure({ code: why.code, message: `${why.unsure ? 'Maybe not' : 'Not'} captured to ${inboxOf(one.level)} yet: ${begins(one)}. ${why.message}`, hint: AGAIN }, undefined,
    awayFrom(one.level, why.unsure ? 'a capture may not be there yet.' : 'a capture is not there yet.', AGAIN))
}
/** It goes back into its box when nothing is typed there; else it waits beside it. */
function refused(one: Sent, why: Failure): void {
  const box = boxOf(one.from)
  const isBack = putBack(one)
  if (isBack) refusals.set(box, why)
  else Object.assign(one, { state: 'refused', why })
  if (isBack ? capturing.value && boxOf(capturing.value) === box : isShown(one)) return
  tellFailure({ ...why, message: `${why.unsure ? 'Maybe not' : 'Not'} captured to ${inboxOf(one.level)}: ${why.message}` }, { label: 'Open it again', run: () => { capturing.value = one.from } },
    awayFrom(one.level, why.unsure ? 'a capture may not be there.' : 'a capture was not kept.', whyIn(one.level)))
}
/** Whether something is typed or put in the box that it came from. */
export const isTaken = (from: Capturing): boolean => !!draftOf(placeOf(from)).state.text || taken.has(boxOf(from))
/** Have it in the box that it came from, unless something else is there. */
export function putBack(one: Sent): boolean {
  if (isTaken(one.from)) return false
  if (one.typing.texts.text) draftOf(placeOf(one.from)).typed(one.typing)
  if (one.file) taken.set(boxOf(one.from), one.file)
  end(one)
  return true
}
/** Say what became of it, with an Undo that has the text in the box again. */
function done(one: Sent, answer: Answer): void {
  const { level, body, typing, from, open } = one
  const isLog = answer.kind === 'log'
  const to = isLog ? pageIn(level, 'daily', answer.day ?? '') : asItIs(pageIn(level, 'inbox')) // where it shows, whatever was filtered there
  end(one)
  changed(captured(answer, level, body.text), typing.texts.text ? savedUndo(draftOf(placeOf(from)), typing, answer, () => undefined) : takenBack(level, answer), {
    act: { label: isLog ? 'Open the log' : 'Open the Inbox', run: () => { capturing.value = null; void open(to) } },
    warnings: warningsIn(answer),
  })
}
/** The Library has the file already, and nothing took what was typed with it: that stays. */
function inLibrary(one: Sent, { id, name, warnings = [] }: Answer): void {
  const { level, body: { text }, open } = one
  one.file = null
  const isBack = !text || putBack(one)
  if (!text) end(one)
  else if (!isBack) Object.assign(one, { state: 'refused', why: { code: 'LIBRARY_FILE_THERE', message: `${visible(name)} is in the Library already, so nothing took this text`, hint: 'Capture it as a note, or discard it.' } })
  const still = text ? `What you typed is still ${isBack ? 'in the box' : 'there'}.` : null
  tell(`Nothing was captured: ${visible(name)} is in the Library already.${still ? ` ${still}` : ''}`, {
    on: awayFrom(level, 'nothing was captured: that file is in the Library already.', still), warnings, act: { label: 'Open it', run: () => { capturing.value = null; void open(openIn(level, { id, type: 'library_file' })) } },
  })
}

/** Throw it away, with Undo. */
export async function discard(one: Sent): Promise<void> {
  const keeper = keeperOf(one)
  const { text } = keeper.state
  if (!await attempt(() => keeper.discard())) return
  all.delete(one.id)
  changed(`Discarded what was not captured: ${begins(one)}`, inPage(one.level, 'what was not captured was discarded', async () => {
    all.set(one.id, one)
    if (text) await keeper.back(text, null)
  }))
}

/** What the level says of those that other pages sent, and that are not captured: `left` is all there are. */
export function heardLeft(level: string, left: readonly NowTyped[], open: Sent['open']): void {
  const ids = left.map(({ of }) => of.slice(OF.length))
  for (const one of sentIn(level)) if (one.state === 'left' && !ids.includes(one.id)) end(one) // it came after all
  draftOf(placeOf({ level })) // where each goes back to
  for (const [at, now] of left.entries()) {
    const id = ids[at] ?? ''
    if (own.has(id) || !now.texts) continue
    const { read_on, ...texts } = now.texts
    const { text, kind, keep, about } = texts
    const body = { text: String(text), kind, keep, about: Array.isArray(about) ? about[0] : undefined, read_on } as Body
    const one = begin({ id, level, from: { level }, typing: { texts, was: {} }, body, open, file: null }, 'left')
    const keeper = keeperOf(one)
    keeper.shows('a capture')
    keeper.seen(now)
  }
}

/** For a test: a page that starts anew has none. */
export function forgetUnderWay(): void {
  for (const one of all.values()) one.state = 'over'
  for (const each of [all, own, turns, refusals]) each.clear()
}
