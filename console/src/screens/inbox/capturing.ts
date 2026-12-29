// Quick capture (screen 3): what the box is opened with, and what stays when it closes. Its text is a
// draft on the server, as every other that is typed (`drafts.ts`); a file is kept by this page alone
// until it is captured, so the browser asks before that is lost.
import { shallowReactive, shallowRef } from 'vue'
import type { About } from '../../about'
import { get, inLevel } from '../../api'
import { draftOf, type NowTyped, type Place } from '../../drafts'
import { labelOf } from '../../levels'
import { visible } from '../../text'
import { askBeforeLosing } from '../../unsaved'

export const KINDS = ['note', 'task', 'idea', 'link', 'file', 'log'] as const
export type Kind = (typeof KINDS)[number]

/** `level`: where it goes, which stays while the box is open, whatever the page behind it does. */
export interface Capturing {
  level: string
  /** It was opened in Global, which holds nothing of its own. */
  fromGlobal?: boolean
  /** What the page is about that it was opened over. */
  about?: About | null
  /** It was opened by "Make a task" of that page, and says this to begin with. What is typed there is a
   * draft of its own, so it is not mixed with a thought that was left in the level's box. */
  task?: string
  /** What it says to begin with, as if it was typed there (`takeNote`). */
  text?: string
}
/** What the box is open for; null while it is closed. */
export const capturing = shallowRef<Capturing | null>(null)
/** Have the box go on to the next one, while what was typed there is still on its way; null when it has
 * nothing on its way that it is to close after. */
export const goesOn = shallowRef<(() => void) | null>(null)
/** Whether the box stays for the next one, for as long as this page lives. */
export const staysOpen = shallowRef(false)

/** A file in the box, under the name that it will have. */
export interface Taken { file: File; name: string; isPicture: boolean }
/** By the box that each is in (`boxOf`). */
export const taken = shallowReactive(new Map<string, Taken>())
askBeforeLosing(() => taken.size > 0)

export const SAVE = 'inbox.capture'
/** The place of its draft: the level's box has one, and each thing that a task is made about. It is of a
 * name and not of the thing itself, so it stays when that goes, and Personal's things have one here. */
export const placeOf = ({ level, about, task }: Capturing): Place => (task === undefined || !about
  ? { level, save: SAVE, name: 'quick capture' }
  : { level, save: SAVE, of: `about:${about.id}`, name: `a task about ${about.name}` })
/** One word for each box there can be. */
export const boxOf = (to: Capturing): string => JSON.stringify([to.level, placeOf(to).of])
const known = new Set<string>()
/** Have what was typed in a box the last time, before it is opened: the letters that come right after its
 * key go on from that, and are no second text beside it. */
export async function readTyped(to: Capturing): Promise<void> {
  const [place, box] = [placeOf(to), boxOf(to)]
  if (known.has(box)) return
  known.add(box)
  try {
    draftOf(place).seen((await get<{ typed: NowTyped }>(inLevel(to.level, 'drafts', place.of ? `${SAVE}:${place.of}` : SAVE, 'typed'))).typed)
  } catch { // the box asks again as it opens
    known.delete(box)
  }
}
/** Open the box for a task about a thing, which says `text` to begin with. It is open before the server
 * says whether a text was left there, so that no letter is lost: when both are there, both show. */
export function makeTask(level: string, about: About, text = ''): void {
  capturing.value ??= { level, about, task: text }
}
/** Open the level's box with a note that says `text`, for a page that has the words already. It is what is
 * typed there from then on: nothing is captured before its reader says so. A text or a file that was left
 * in the box stands below it, as it was. */
export function takeNote(level: string, text: string, fromGlobal = false): void {
  capturing.value ??= { level, text, fromGlobal }
}
export const inboxOf = (level: string): string => `${visible(labelOf(level))}’s Inbox`

const LONE_ADDRESS = /^https?:\/\/\S+$/i
/** Whether a text is a web address and nothing else, which makes it a link: the server's rule. */
export const isAddress = (text: string): boolean => LONE_ADDRESS.test(text.trim())
export const linesOf = (text: string): number => text.trim().split('\n').filter((line) => line.trim()).length

const two = (part: number) => String(part).padStart(2, '0')
/** What a file is taken as. A picture of the clipboard has no name but `image.png`, whatever it shows:
 * it is named by the time instead. */
export function takenAs(file: File, now = new Date()): Taken {
  const isPicture = file.type.startsWith('image/')
  const nameless = !file.name || isPicture && /^image\.\w+$/.test(file.name)
  const ending = /\.\w+$/.exec(file.name)?.[0] ?? (isPicture ? `.${file.type.slice('image/'.length).replace(/\W.*$/, '')}` : '')
  const day = `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`
  return { file, isPicture, name: nameless ? `${day} ${two(now.getHours())}.${two(now.getMinutes())}${ending}` : file.name }
}

/** For a test: a page that starts anew has none. */
export function forgetCapture(): void {
  capturing.value = goesOn.value = null
  staysOpen.value = false
  taken.clear()
  known.clear()
}
