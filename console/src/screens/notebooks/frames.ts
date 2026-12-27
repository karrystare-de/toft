// JupyterLab's page of each level that was opened, each in a frame that stays for as long as this
// page does: a frame that is moved in the page, or taken from it, loads anew, and what was not saved
// in it is lost. So no screen has one. They all lie in one box over the page (`LabFrames.vue`), and
// one shows where the screen of its level keeps a place for it.
//
// What is in a frame is JupyterLab's, on an address of its own: this page can't look into it, nor it
// into this one. They tell each other what they must (`public/lab.js`), and nothing more is taken
// from there than is read here: a cell's output runs in that page, and may say anything.
import { nextTick, reactive, shallowReactive } from 'vue'
import type { Server } from './shapes'

/** One level's JupyterLab, as its page says it is. */
interface Lab {
  /** The JupyterLab it is of: each start makes another one. */
  of: string
  /** The console it goes through, by when that began. */
  readonly through: string
  /** Whether that one is gone: the page in the frame reaches JupyterLab no more. */
  isCut: boolean
  /** Which frame it is in: another number is another frame. */
  readonly frame: number
  /** The notebook in front, by its path in the level's folder. */
  notebook: string | null
  /** What is open there, by the same paths. */
  open: string[]
  /** What of it has changes that are not saved. */
  unsaved: string[]
  /** Whether JupyterLab's own page is there, and hears what it is told. */
  isUp: boolean
  /** A notebook that it was to open and did not. */
  notOpened: string | null
}
/** Where a screen keeps a place for its level's. */
interface Place {
  box: HTMLElement
  /** Where the focus goes when it leaves JupyterLab. */
  leave: () => void
}
export const labs = reactive(new Map<string, Lab>())
export const places = shallowReactive(new Map<string, Place>())
/** The frames in the page, by level. */
export const frames = new Map<string, HTMLIFrameElement>()

const ANSWERS_IN = 10_000 // ms, that a save may take before the reader is asked
const MOST = 200 // names of what is not saved
const LONGEST = 1000 // characters of one
const alt = (digit: number): [string, KeyboardEventInit] => [`Alt+${digit}`, { key: String(digit), code: `Digit${digit}`, altKey: true }]
/** The console's keys that JupyterLab's page hands over. Alt+E is there too, and goes out of it. */
const KEYS = new Map<unknown, KeyboardEventInit>([
  ['F1', { key: 'F1', code: 'F1' }],
  ['Ctrl+K', { key: 'k', code: 'KeyK', ctrlKey: true }],
  ['Ctrl+Shift+Space', { key: ' ', code: 'Space', ctrlKey: true, shiftKey: true }],
  ...[1, 2, 3, 4, 5, 6, 7, 8, 9].map(alt),
])

let made = 0
/** Have a frame for `level` when a JupyterLab runs there, and none when none does. One with something
 * that is not saved stays as it is, also without one: its page goes on with the next. It does not
 * when the console was started again (`through`), and stays to be copied from. */
export function follow(level: string, server: Server | null, through: string): void {
  const lab = labs.get(level)
  const of = server && `${server.pid} ${server.since}`
  if (lab) lab.isCut = lab.through !== through
  if (lab && lab.of === of && !lab.isCut) return
  if (lab?.unsaved.length) {
    if (of) lab.of = of
  } else if (of) labs.set(level, { of, through, isCut: false, frame: (made += 1), notebook: null, open: [], unsaved: [], isUp: false, notOpened: null })
  else labs.delete(level)
}

/** Of each level: what is not saved. */
export const notSaved = (): boolean => [...labs.values()].some(({ unsaved }) => unsaved.length > 0)

/** JupyterLab's own page: the frame has a small one of the console's in it, which has that. */
const inner = (level: string): HTMLIFrameElement | null => frames.get(level)?.contentDocument?.querySelector('iframe') ?? null

function tell(level: string, said: object): void {
  const page = inner(level)
  page?.contentWindow?.postMessage({ toft: 'console', ...said }, new URL(page.src).origin)
}

/** Give the keyboard to JupyterLab. */
export function enter(level: string): void {
  if (passing) return
  frames.get(level)?.focus()
  // it is still the one with the focus in the small page, from the last time, and then `focus` does
  // nothing: the keys would go nowhere
  inner(level)?.blur()
  inner(level)?.focus()
  tell(level, { focus: true })
}

let passing = false // the focus only comes by on its way out of the frame
/** Do what the key of the console's does: as if it was pressed where JupyterLab shows. When it does
 * nothing, or what it opened is gone again, the focus is JupyterLab's as before. */
async function press(level: string, key: KeyboardEventInit): Promise<void> {
  const box = places.get(level)?.box
  if (!box) return
  passing = true
  box.focus({ preventScroll: true })
  passing = false
  box.dispatchEvent(new KeyboardEvent('keydown', { ...key, bubbles: true, cancelable: true }))
  await nextTick()
  if (document.activeElement === box) enter(level)
}

/** The notebook that a page has made for its reader, by level: JupyterLab opens it as soon as there is
 * one. It is here until that says it did, as the page in the frame may load anew meanwhile. */
export const wanted = reactive(new Map<string, string>())
/** Have `notebook` in front in the level's JupyterLab. */
export function show(level: string, notebook: string): void {
  wanted.set(level, notebook)
  const lab = labs.get(level)
  if (!lab) return
  lab.notOpened = null
  if (lab.isUp) tell(level, { open: notebook })
}
/** It is gone: close it there, when nothing was written in it since. */
export function closed(level: string, notebook: string): void {
  if (wanted.get(level) === notebook) wanted.delete(level)
  if (labs.get(level)?.isUp) tell(level, { close: notebook })
}

const saves = new Map<number, (left: string[]) => void>()
let asked = 0
/** Have JupyterLab save what is not saved, and give what still is not. */
export function saveAll(level: string): Promise<string[]> {
  const unsaved = () => labs.get(level)?.unsaved ?? []
  if (!unsaved().length) return Promise.resolve([])
  const mine = (asked += 1)
  return new Promise((done) => {
    const answer = (left: string[]) => {
      clearTimeout(late)
      saves.delete(mine)
      done(left)
    }
    const late = window.setTimeout(() => { answer(unsaved()) }, ANSWERS_IN)
    saves.set(mine, answer)
    tell(level, { save: mine })
  })
}

const namesIn = (said: unknown): string[] =>
  (Array.isArray(said) ? said.slice(0, MOST) : []).filter((one): one is string => typeof one === 'string').map((one) => one.slice(0, LONGEST))

/** What a page in a frame said. */
export function heard({ data, origin, source }: MessageEvent): void {
  const level = [...labs.keys()].find((one) => {
    const page = inner(one)
    return !!page && page.contentWindow === source && new URL(page.src).origin === origin
  })
  const lab = level === undefined ? undefined : labs.get(level)
  if (level === undefined || !lab || data?.toft !== 'lab') return
  const key = KEYS.get(data.keys)
  if (key) void press(level, key)
  else if (data.keys === 'Alt+E') places.get(level)?.leave()
  if ('unsaved' in data) {
    lab.open = namesIn(data.open)
    lab.unsaved = namesIn(data.unsaved)
    lab.notebook = namesIn([data.notebook])[0] ?? null
    lab.isUp = true
    if (wanted.has(level)) tell(level, { open: wanted.get(level) })
  }
  const answered = data.opened ?? data.notOpened
  if (answered !== undefined && answered === wanted.get(level)) {
    wanted.delete(level)
    lab.notOpened = 'notOpened' in data ? answered : null
  }
  if ('saved' in data) saves.get(data.saved)?.(namesIn(data.left))
}

/** The page goes: nothing of it is here for another one. */
export function forget(): void {
  labs.clear()
  places.clear()
  frames.clear()
  wanted.clear()
}
