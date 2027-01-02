// A kit as a zip for another computer (`toolkit.zip`): which one was picked last, which ones toft has, and
// the one that is being made.
//
// The tab that asked for a zip follows it to its end, wherever its reader is by then, and has the browser save
// it. Nobody else does: a zip that another tab or a terminal makes is seen here as it goes (`GET zips`), stands
// in the lists once it is there, and is saved when somebody asks for it. So no zip is saved twice.
import { computed, onBeforeUnmount, shallowReactive, watch } from 'vue'
import { beSure, type Failure, failureOf, get, inLevel, type Issue, post } from '../../api'
import { keep, keptOf } from '../../asleft'
import { near } from '../../days'
import { turn } from '../../following'
import { notActive } from '../../levels'
import { attempt, changed, tell, tellNotDone } from '../../notices'
import { usePoll } from '../../poll'
import { midnight } from '../../time'
import { takenBack, type Told } from '../../undos'
import type { Started } from '../search/form'
import { failureIn, followAt, runs } from '../search/started'

export type Size = 'slim' | 'box' | 'package'
export type System = 'windows' | 'linux'
/** Which zip: `slim` is one file for every system. */
export interface Which { kit: string; size: Size; system: System | null }
/** One that toft has. `run`: what starts the kit, typed in its folder there. */
export interface Zip extends Which { id: string; file: string; bytes: number; run: string; made_at: string; last_day: string }
/** What a zip is built from. `got`: the bytes that are here, of `bytes` (null: nobody knows before). */
export interface Part { part: string; system: System; bytes: number | null; state: 'there' | 'waits' | 'coming' | 'whole'; got: number }
/** `can_cancel`: this console stops it; else it is stopped where it was started. */
export interface Making extends Which { run_id: string; step: 'downloading' | 'packing'; parts: Part[]; can_cancel: boolean }
export interface Listed { zips: Zip[]; making: Making | null }
/** What one that could be made weighs, and what is downloaded for it; `id` of one that is there, made of
 * the kit as it is now. A part of 0 bytes is none: the kit has no packages. */
export interface OneSize {
  size: Size; system: System | null; bytes: number; at_least: boolean; download_bytes: number
  parts: { part: string; system: System; bytes: number | null; there: boolean }[]
  id: string | null; last_day: string | null
}

// -- in words -------------------------------------------------------------------------------------

export const SIZES: readonly { size: Size; name: string }[] = [
  { size: 'slim', name: 'The tool alone' }, { size: 'box', name: 'With uv' }, { size: 'package', name: 'With everything' },
]
export const SYSTEMS: readonly { system: System; name: string }[] = [{ system: 'linux', name: 'Linux' }, { system: 'windows', name: 'Windows' }]
const onSystem = (system: System) => SYSTEMS.find((one) => one.system === system)?.name ?? system
/** `With uv, for Windows`. */
export const nameOf = ({ size, system }: Omit<Which, 'kit'>): string =>
  `${SIZES.find((one) => one.size === size)?.name ?? size}${system ? `, for ${onSystem(system)}` : ''}`
/** The same inside a sentence. */
export const saysOf = (which: Omit<Which, 'kit'>): string => nameOf(which).replace(/^./, (first) => first.toLowerCase())
export const partNamed = ({ part, system }: Pick<Part, 'part' | 'system'>): string =>
  `${{ python: 'Python', wheels: 'its packages' }[part] ?? part} for ${onSystem(system)}`
/** The last day that toft has it: `until Fri 8 Jan`. */
export const untilDay = (day: string): string => (day <= midnight() ? 'until tonight' : `until ${near(day, midnight())}`)
/** What is typed on the other computer, in the folder that the zip is in. Windows has no `unzip`, and its
 * `tar` takes a zip, which that of Linux does not. The tool alone is the same file for both, and needs uv
 * there, which unpacks it on both. */
export const linesFor = ({ file, kit, run, size, system }: Zip): string => {
  const unpack = size === 'slim' ? `uv run --no-project python -m zipfile -e ${file} .` : system === 'windows' ? `tar -xf ${file}` : `unzip ${file}`
  return [unpack, `cd ${kit}`, `${run} --help`].join('\n')
}

// -- what was picked last, in any level -----------------------------------------------------------

const EVERYWHERE = ['personal', 'everywhere'] as const
/** `isFirst`: no system was picked yet. */
export const picked = computed((): { size: Size; system: System; isFirst: boolean } => {
  const { 'zip-size': size, 'zip-system': system } = keptOf(...EVERYWHERE) ?? {}
  const its = SYSTEMS.find((one) => one.system === system)?.system
  return { size: SIZES.find((one) => one.size === size)?.size ?? 'box', system: its ?? 'windows', isFirst: !its }
})
export const pick = ({ size, system }: { size?: Size; system?: System }): void =>
  keep(...EVERYWHERE, { ...(size && { 'zip-size': size }), ...(system && { 'zip-system': system }) })
/** That of `kit`, as the last one was. */
export const asLast = (kit: string): Which => ({ kit, size: picked.value.size, system: picked.value.size === 'slim' ? null : picked.value.system })
export const isSame = (one: Which, other: Which): boolean => one.kit === other.kit && one.size === other.size && one.system === other.system

// -- what there is in a level ---------------------------------------------------------------------

/** What this tab asked for, until it has ended. */
interface Mine extends Which { run_id: string | null; can_cancel: boolean }
/** What came of the last one that this tab asked for. `part`: what was on its way as it failed; `said`: a
 * program's own words. */
export interface Ended extends Which { zip: Zip | null; isAnew: boolean; failure: Failure | null; part: string | null; said: string | null; warnings: Issue[] }
/** `turns`: how often one was made, stopped or deleted, as other parts are here since then. */
interface Here { zips: Zip[] | null; making: Making | null; mine: Mine | null; ended: Ended | null; turns: number }
const NOTHING: Here = { zips: null, making: null, mine: null, ended: null, turns: 0 }
const known = shallowReactive(new Map<string, Here>()) // by the level
export const zipsOf = (level: string): Here => known.get(level) ?? NOTHING
const set = (level: string, now: Partial<Here>): void => { known.set(level, { ...zipsOf(level), ...now }) }

/** The one that is being made. `isMine`: this tab asked for it. */
export interface Going extends Which { run_id: string | null; can_cancel: boolean; isMine: boolean; step: 'begins' | Making['step']; parts: Part[] }
const isOf = (mine: Mine, making: Making): boolean => (mine.run_id ? mine.run_id === making.run_id : isSame(mine, making))
export function goingIn(level: string): Going | null {
  const { making, mine } = zipsOf(level)
  if (making) return { ...making, isMine: !!mine && isOf(mine, making) }
  return mine && { ...mine, isMine: true, step: 'begins', parts: [] }
}
/** Why it can't be stopped here; null when it can. */
export const cannotStop = ({ run_id: run, can_cancel: can, isMine }: Going): string | null =>
  (run && can ? null : isMine ? 'It has not begun yet' : 'It was started in a terminal or a notebook: stop it there')
/** What of it comes just now, and how far that is. */
export const comesIn = ({ parts }: Pick<Going, 'parts'>): Part | undefined => parts.find(({ state }) => state === 'coming')
/** For a screen reader, which hears it as the part changes and not each second. */
export const toldOf = (going: Going): string => {
  const coming = comesIn(going)
  return coming ? `${partNamed(coming)} is being downloaded.` : going.step === 'packing' ? 'The zip is being written.' : ''
}

const users = new Set<{ level: () => string; now: () => Promise<void> }>()
const usersOf = (level: string) => [...users].filter((one) => one.level() === level)
const lookAgain = async (level: string): Promise<void> => void (await Promise.all(usersOf(level).map(({ now }) => now())))
/** Ask for the zips of a level while the component is on the page: again and again while one is made. */
export function useZips(level: () => string): void {
  const { now } = usePoll<Listed>({
    ask: (signal) => get(inLevel(level(), 'zips'), {}, signal),
    got: ({ zips, making: now }) => {
      const { making: was, mine, turns } = zipsOf(level())
      // this tab's own goes on until its call has ended, which is heard a moment later
      const making = now ?? (was && mine && isOf(mine, was) ? was : null)
      set(level(), { zips, making, turns: turns + (was && !making ? 1 : 0) })
    },
    every: () => (goingIn(level()) ? 1000 : null),
    turn: () => (goingIn(level()) ? turn() : undefined),
    key: level,
    whenShown: true,
  })
  const me = { level, now }
  users.add(me)
  onBeforeUnmount(() => {
    users.delete(me)
    if (!usersOf(level()).length) set(level(), { making: null }) // nobody hears how it goes on
  })
}
const shown = new Set<() => string>()
const pageOf = (level: string, kit: string) => `${level} ${kit}`
const isShown = (level: string, kit: string) => [...shown].some((of) => of() === pageOf(level, kit))
/** For a kit's page, which says itself what came of its zip, until it is left: no notice does. */
export function useEnded(level: () => string, kit: () => string): void {
  const me = () => pageOf(level(), kit())
  const forget = (of: string, its: string) => { if (zipsOf(of).ended?.kit === its && !isShown(of, its)) set(of, { ended: null }) }
  shown.add(me)
  watch([level, kit], (_, [of, its]) => forget(of, its))
  onBeforeUnmount(() => {
    shown.delete(me)
    forget(level(), kit())
  })
}
/** Another one was picked. */
export const forgetEnded = (level: string): void => { if (zipsOf(level).ended) set(level, { ended: null }) }

/** The kit whose page is opened to pick a size: that has the focus there. */
let wanted: string | null = null
export const wantSizes = (level: string, kit: string): void => { wanted = pageOf(level, kit) }
export function wantsSizes(level: string, kit: string): boolean {
  const isWanted = wanted === pageOf(level, kit)
  wanted = null
  return isWanted
}

// -- what is done ---------------------------------------------------------------------------------

type Open = () => unknown // to the page of its kit

/** Have the browser save it, through the console's own guard as a file of the library, and say so: on the
 * kit's page, or in a notice that leads there. */
async function save(level: string, zip: Zip, isAnew: boolean, open: Open, warnings: Issue[] = []): Promise<void> {
  if (!await attempt(beSure)) return
  const link = document.createElement('a')
  link.href = inLevel(level, 'zips', zip.id, 'file')
  link.download = zip.file
  link.click()
  const { kit, size, system } = zip
  set(level, { ended: { kit, size, system, zip, isAnew, failure: null, part: null, said: null, warnings } })
  if (isShown(level, kit)) return
  tell(`${zip.file} is saved by the browser.`, {
    hint: `toft ${isAnew ? 'keeps' : 'still had'} it, ${untilDay(zip.last_day)}.`, act: { label: 'How it starts there', run: open }, warnings,
  })
}
const sayStopped = () => tell('Stopped. No zip was made.', { hint: 'What was downloaded whole stays for the next one.' })

/** Get a zip, which the browser saves: the one that toft has of the kit as it is now, or a new one. It goes
 * on when its reader leaves the page. */
export async function getZip(level: string, which: Which, open: Open): Promise<void> {
  const why = notActive(level)
  if (why) return tell(why)
  const going = goingIn(level)
  // the tool alone needs nothing of what the other one downloads
  if (going && (which.size !== 'slim' || zipsOf(level).mine)) return tell(`The zip of ${going.kit} is being made.`, { hint: 'One at a time. Alt+C stops it.' })
  set(level, { mine: { ...which, run_id: null, can_cancel: false }, ended: null })
  let now: Started | null = null
  let failure: Failure | null = null
  try {
    const { started } = await post<{ started: string }>(inLevel(level, 'zips'), { ...which, once: crypto.randomUUID() })
    void lookAgain(level)
    now = await followAt<Started>(inLevel(level, 'started', started), started, ({ ended }) => ended, {
      runs,
      told: () => undefined, // while the console gives no answer, as the page says: the zip goes on
      see: ({ ended, run_id: run, can_cancel: can }) => { if (!ended) set(level, { mine: { ...which, run_id: run, can_cancel: !!can } }) },
    })
    failure = now.status === 'cancelled' ? null : failureIn(now)
  } catch (error) {
    failure = failureOf(error)
  }
  const report = now?.report as (Zip & { already: boolean; said?: string }) | null | undefined
  const isMade = !failure && now?.status !== 'cancelled' && !!report
  if (isMade) await save(level, report, !report.already, open, now?.warnings) // it shows as being made until then
  const { making, mine, turns } = zipsOf(level)
  const its = making && mine && isOf(mine, making) ? making : null
  const coming = its && comesIn(its)
  set(level, { mine: null, making: its ? null : making, turns: turns + 1 })
  if (failure) {
    set(level, { ended: { ...which, zip: null, isAnew: false, failure, part: coming ? partNamed(coming) : null, said: report?.said ?? null, warnings: now?.warnings ?? [] } })
    if (!isShown(level, which.kit)) tellNotDone(failure, `A zip of ${which.kit}`, 'made', `No zip of ${which.kit} was made`, { label: 'To its page', run: open })
  } else if (!isMade) sayStopped()
  await lookAgain(level)
}
/** Have one again that toft has. */
export async function saveAgain(level: string, zip: Zip, open: Open): Promise<void> {
  // one that is gone or damaged the browser would save as a page of words, or not at all
  if (await attempt(() => get(inLevel(level, 'zips', zip.id)))) await save(level, zip, false, open)
  else await lookAgain(level)
}
/** Stop the one that is being made. Whoever asked for it says so; for another tab, this does. */
export async function stopZip(level: string): Promise<void> {
  const going = goingIn(level)
  if (!going?.run_id || cannotStop(going)) return
  const run = going.run_id
  if (await attempt(() => post(inLevel(level, 'runs', run, 'cancel'))) && !going.isMine) sayStopped()
  await lookAgain(level)
}
export async function deleteZip(level: string, zip: Zip): Promise<void> {
  let answer: Told = {}
  const isDone = await attempt(async () => (answer = await post<Told>(inLevel(level, 'zips', zip.id, 'delete'))))
  if (isDone) changed(`${zip.file} is deleted.`, takenBack(answer), { hint: 'toft can make it again.' })
  set(level, { turns: zipsOf(level).turns + 1 })
  await lookAgain(level)
}

/** Whether it may go without a download: what is wrong is that something does not come. */
export const isOfNetwork = ({ code }: Issue): boolean => ['DOWNLOAD_FAILED', 'COMMAND_FAILED', 'COMMAND_MISSING'].includes(code)

/** For a test: a page that starts anew knows nothing. */
export function forgetZips(): void {
  known.clear()
  wanted = null
}
