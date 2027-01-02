// What a run is made again with, and what becomes of it once it was started.
import { computed, onBeforeUnmount, ref } from 'vue'
import type { Router } from 'vue-router'
import { failureOf } from '../../api'
import { besidesReport } from '../../brokenrows'
import { copyText } from '../../copy'
import { pageIn } from '../../levels'
import { awayFrom, changed, failedFrom, namesNothing, nextAct, tell, tellFailure } from '../../notices'
import { takenBack, type Told } from '../../undos'
import type { Started } from '../search/form'
import { follow, failureIn } from '../search/started'
import { watchOver } from '../storage/backups'
import type { Command, Saved } from './shapes'

/** `01K0ABCDEF…`: the start of a run's id, which stands for it. */
export const shortId = (id: string): string => (id.length > 10 ? `${id.slice(0, 10)}…` : id)

const REST = 700 // ms: the second click of two comes after the first was answered
/** The run whose call is being made again (`RerunRun`), one at a time: `busy` says why no other.
 * `changes`: its form opens first, whatever history kept. */
export function useRerun() {
  const of = ref<string | null>(null)
  const changes = ref(false)
  const resting = ref(false)
  let rest: number | undefined
  onBeforeUnmount(() => clearTimeout(rest))
  const busy = computed(() => (of.value || resting.value ? 'It is being started' : null))
  function start(runId: string, change = false): void {
    if (busy.value) return
    changes.value = change
    of.value = runId
  }
  function done(): void {
    of.value = null
    resting.value = true
    rest = window.setTimeout(() => { resting.value = false }, REST)
  }
  return { of, changes, busy, start, done }
}

/** Why the call of this run can't be made again now, as its row in a list knows it. */
export const cannotRerun = ({ status, parent }: { status: string; parent: string | null }): string | null =>
  (status === 'running' ? 'It is still running: wait for it to end, or cancel it' : parent ? 'It was a part of another run: re-run that one' : null)

const asking = new Map<string, string>()
/** The key of the re-run of a run that is asked for (`once`): the same one until an answer says
 * that it was started, as an answer that got lost may have been that one. */
export function onceFor(level: string, runId: string): string {
  const of = `${level}/${runId}`
  const key = asking.get(of) ?? crypto.randomUUID()
  asking.set(of, key)
  return key
}
export const wasStarted = (level: string, runId: string): boolean => asking.delete(`${level}/${runId}`)

/** Say which run a call that was started became, as soon as history has it, or why it became
 * none. Nobody waits for it: it goes on when the reader leaves the page. */
export async function sayRun(level: string, startedId: string, operation: string, router: Router, dry: boolean): Promise<void> {
  if (!dry) void watchOver(level, operation, startedId)
  let now: Started
  try {
    now = await follow(level, startedId, ({ ended, run_id: run }) => ended || run)
  } catch (error) {
    return tellFailure(failureOf(error))
  }
  const { run_id: run } = now
  const act = run ? nextAct('Open', () => router.push(pageIn(level, 'runs', run))) : undefined
  const error = now.ended && failureIn(now)
  if (error) return tellFailure({ code: error.code, hint: besidesReport(error).hint, message: `The re-run of ${operation} failed: ${error.message}` }, act, failedFrom(level, namesNothing(`the re-run of ${operation} failed.`)))
  const went = now.ended ? 'ended' : 'started' // the run of a restore is known only then
  const on = awayFrom(level, namesNothing(`the re-run of ${operation} ${went}.`), dry ? DRY : null)
  if (run) return tell(`Re-run of ${operation} ${went} as run ${shortId(run)} (runs.rerun).`, { act, hint: besides(now, dry), on })
  tell(`Re-run of ${operation} ended (runs.rerun).`, { hint: besides(now, dry), on })
}
const DRY = 'It was a dry run, and so is this one: it only says what it would do.'
const TOLD = ['PARAMS_ADDED', 'PARAM_AS_TEXT']
/** What the reader could not know from "started": that it does nothing, or that the call is not
 * the first one to the letter (a param the operation gained, whose default was taken). */
const besides = ({ warnings }: Started, dry: boolean): string | null => [
  ...(dry ? [DRY] : []),
  ...warnings.filter(({ code }) => TOLD.includes(code)).map(({ message }) => message),
].join(' ') || null

/** Say that a preset was saved. Its Undo archives it, or gives its name the call that it had. */
export const saidSaved = (level: string, saved: Saved & Told): void =>
  changed(`${saved.replaced ? 'Replaced' : 'Saved'} the preset ${saved.name} (runs.preset_save).`, takenBack(level, saved))

/** What a preset of this call is called until its owner says otherwise: `storage_list_raw`. */
export function nameFor(operation: string, about: string | null): string {
  const on = about && /^[\w.:/-]{1,40}$/.test(about) ? `_${about}` : ''
  const plain = `${operation}${on}`.toLowerCase().replace(/[^a-z0-9]+/g, '_')
  return plain.replace(/^_+|_+$/g, '').slice(0, 60)
}

const COMMAND_SHOWN = 300 // characters of a command in the notice
/** Put a call's command on the clipboard, and say what is left to type in it. `level`: whose things it names. */
export async function copyCommand(level: string, { command, lacks, folder }: Command): Promise<void> {
  await copyText(command, 'the command', `Here it is, to select: ${command}`, level)
  const said = command.length > COMMAND_SHOWN ? `${command.slice(0, COMMAND_SHOWN)}…` : command
  tell(`Copied: ${said}`, { on: awayFrom(level, 'a command was copied.', lacks.length ? 'Something is left to type in it.' : null), hint: [
    `Paste it in bash or PowerShell${folder ? ', in the folder you started the console in' : ''}.`,
    ...(lacks.length ? [`Type what run history never kept in the place of ${lacks.map((name) => `<${name.replace(/_/g, '-')}>`).join(', ')}.`] : []),
  ].join(' ') })
}
