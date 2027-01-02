// The secret that toft put on the clipboard last, and what becomes of it: how long it stays, and
// whether toft took it off or something else was copied since. The page never has the secret, nor
// reads the clipboard: the server says what it knows of its own copy. It goes on being asked when
// the reader opens another page, until the copy has ended.
import { shallowRef } from 'vue'
import { get, inLevel, type Issue } from '../../api'
import { awayFrom, namesNothing, type Notice, notice, tell } from '../../notices'
import { visible } from '../../text'
import type { ClipState, Copied, OnClipboard } from './shapes'

export interface Held {
  level: string
  profile: string
  copy: string
  state: ClipState
  /** Seconds that are left, and of how many. */
  left: number
  of: number
  /** What its reader has to know while it is there. */
  warnings?: Issue[]
}
export const held = shallowRef<Held | null>(null)

const SECOND = 1000
const ASK_EVERY = 2 // seconds: another program may copy something at any moment
const LATE = 5 // seconds that toft may take to say that it took it off
const SAID_FOR = 60 * SECOND // how it ended shows this long
let until = 0
let ticks = 0
let timer: number | undefined
let asking = false
let mine: Notice | null = null // the notice of the copy, which the one of its end may take the place of

/** How a copy ended, in words. */
export const ENDED = {
  cleared: {
    of: (name) => `The clipboard was cleared: ${name}’s secret is no longer on it`,
    elsewhere: 'the clipboard was cleared, so a secret is no longer on it.',
  },
  changed: {
    of: () => 'You copied something else since, so toft left the clipboard as it is',
    elsewhere: 'you copied something else after a secret, so toft left the clipboard as it is.',
  },
  unknown: {
    of: (name) => `toft can’t say whether ${name}’s secret is on the clipboard: copy something else to be sure`,
    elsewhere: 'toft can’t say whether a secret is still on the clipboard. Copy something else to be sure.',
  },
} as const satisfies Record<Exclude<ClipState, 'on'>, { of: (name: string) => string; elsewhere: string }>

function show(now: Held): void {
  held.value = now
  clearTimeout(timer)
  timer = now.state === 'on' ? window.setTimeout(() => void tick(), SECOND) : window.setTimeout(() => { held.value = null }, SAID_FOR)
}
function begin(now: Held): void {
  until = Date.now() + now.left * SECOND
  ticks = 0
  show(now)
}

/** A secret was copied just now: say so, and how it ends. What the copy warned of is in the notice by itself, as `attempt`
 * made it. */
export function took(level: string, { profile, copy, clears_in_s: left, warnings }: Copied, act: Notice['act'], production: boolean): void {
  begin({ level, profile, copy, state: 'on', left, of: left, warnings })
  tell(`The ${production ? 'PRODUCTION ' : ''}secret of ${visible(profile)} is on the clipboard for ${left} s, and shown nowhere`, {
    act, on: awayFrom(level, namesNothing(`a ${production ? 'PRODUCTION ' : ''}secret is on the clipboard for ${left} s, and shown nowhere.`)),
  })
  mine = notice.value
}
/** Nobody can tell whether a secret is there that was to be copied: its profile's page says so. */
export const unsure = (level: string, profile: string): void => show({ level, profile, copy: '', state: 'unknown', left: 0, of: 0 })
/** What the server says of the last copy of `level`, as a page opens: one that is on the clipboard
 * still shows, also in another tab than the one it was copied in. */
export function resume(level: string, { copy, profile, state, left_s: left }: OnClipboard): void {
  if (state !== 'on' || !copy || !profile || held.value?.copy === copy) return
  begin({ level, profile, copy, state, left, of: Math.max(left, 30) })
}

async function tick(): Promise<void> {
  const now = held.value
  if (now?.state !== 'on') return
  const over = Math.ceil((until - Date.now()) / SECOND)
  show({ ...now, left: Math.max(0, over) })
  ticks += 1
  if (asking || (over > 0 && ticks % ASK_EVERY)) return
  asking = true
  try {
    const said = await get<OnClipboard>(inLevel(now.level, 'vault', 'copied'))
    if (held.value?.copy !== now.copy) return // another secret was copied meanwhile, and shows
    // the level copied another one since, in another tab: this one is off the clipboard
    if (said.copy !== now.copy) end(said.copy ? 'changed' : 'unknown')
    else if (said.state && said.state !== 'on') end(said.state)
    else if (over < -LATE) end('unknown')
  } catch { // the console does not answer: the shell says so, and here only the copy's end is missing
    if (held.value?.copy === now.copy && over < -LATE) end('unknown')
  } finally {
    asking = false
  }
}
function end(state: Exclude<ClipState, 'on'>): void {
  const now = held.value
  if (!now) return
  show({ ...now, state, left: 0 })
  if (notice.value && notice.value !== mine) return // another change's, with its Undo
  const { of, elsewhere } = ENDED[state]
  tell(of(visible(now.profile)), { on: awayFrom(now.level, elsewhere) })
}
/** Start anew, as a page that was just loaded. */
export function forgetHeld(): void {
  clearTimeout(timer)
  asking = false
  held.value = mine = null
}
/** Whether this profile's secret is on the clipboard now. */
export const isHeld = (level: string, name: string): boolean =>
  held.value?.state === 'on' && held.value.level === level && held.value.profile === name
