// Quick capture (screen 3): what the box is opened with, and what stays when it closes. Its text is a
// draft on the server, as every other that is typed (`drafts.ts`); a file is kept by this page alone
// until it is captured, so the browser asks before that is lost.
import { shallowReactive, shallowRef } from 'vue'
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
}
/** What the box is open for; null while it is closed. */
export const capturing = shallowRef<Capturing | null>(null)
/** Whether the box stays for the next one, for as long as this page lives. */
export const staysOpen = shallowRef(false)

/** A file in the box, under the name that it will have. */
export interface Taken { file: File; name: string; isPicture: boolean }
/** By the level that each is in the box of. */
export const taken = shallowReactive(new Map<string, Taken>())
askBeforeLosing(() => taken.size > 0)

export const placeOf = ({ level }: Capturing): Place => ({ level, save: 'inbox.capture', name: 'quick capture' })
const known = new Set<string>()
/** Have what was typed in a level's box the last time, before it is opened: the letters that come right
 * after its key go on from that, and are no second text beside it. */
export async function readTyped(level: string): Promise<void> {
  if (known.has(level)) return
  known.add(level)
  const place = placeOf({ level })
  try {
    draftOf(place).seen((await get<{ typed: NowTyped }>(inLevel(level, 'drafts', place.save, 'typed'))).typed)
  } catch { // the box asks again as it opens
    known.delete(level)
  }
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
  capturing.value = null
  staysOpen.value = false
  taken.clear()
  known.clear()
}
