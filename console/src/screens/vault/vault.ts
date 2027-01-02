// What the vault's pages do: ask what there is, and add, change, archive and test a profile, or copy
// its secret. Each is a run of its own, and a notice says what came of it, wherever its reader is.
import { nextTick, shallowReactive, shallowRef } from 'vue'
import { type Router, useRouter } from 'vue-router'
import { type Failure, failureOf, get, inLevel, post, warningsIn } from '../../api'
import { useOneAtATime } from '../../changes'
import { focusIfLost } from '../../focus'
import { openedBy } from '../../keys'
import { pageIn } from '../../levels'
import { attempt, awayFrom, changed, tell, tellFailure, whyIn } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import { openIn } from '../artifacts/address'
import type { Begun, Started } from '../search/form'
import { failureIn, follow } from '../search/started'
import { resume, took, unsure } from './clipboard'
import type { Changed, Copied, Forms, OnClipboard, Profile } from './shapes'
import { isProd } from './words'

/** The address of something in a level's vault: `inVault('acme', 'profile', 'erp', 'copy')`. */
export const inVault = (level: string, ...path: string[]): string => inLevel(level, 'vault', ...path)
/** The page of a profile, as every link to it has it: an archived one's has its id, as its name may be
 * another one's now. */
export const pageOf = (level: string, one: Pick<Profile, 'id' | 'artifact_id' | 'name' | 'archived_at'>): string =>
  openIn(level, { type: 'profile', id: one.artifact_id ?? one.id, name: one.name, status: one.archived_at ? 'archived' : 'active' })
const openRun = (router: Router, level: string, run: string) =>
  ({ label: 'Open the run', run: () => router.push(pageIn(level, 'runs', run)) })

/** What the forms ask for on each platform; asked once, as only another toft changes it. */
export function useForms(level: () => string) {
  const forms = shallowRef<Forms | null>(null)
  const { now } = usePoll<Forms>({
    ask: (signal) => get(inVault(level(), 'forms'), {}, signal),
    got: (answer) => { forms.value = answer },
    every: () => null,
  })
  return { forms, now }
}
/** A secret that this level put on the clipboard shows while it is there, wherever it was copied. */
export function useClipboard(level: () => string): void {
  usePoll<OnClipboard>({
    ask: (signal) => get(inVault(level(), 'copied'), {}, signal),
    got: (answer) => { resume(level(), answer) },
    every: () => null,
  })
}

const testing = shallowReactive(new Set<string>()) // by its level and name: a test outlives the page
const keyOf = (level: string, name: string) => `${level}/${name.toLowerCase()}`
export const isTesting = (level: string, name: string): boolean => testing.has(keyOf(level, name))

/** What is done with a profile of `level`; `then` shows what there is now. */
export function useActs(level: () => string, then: () => Promise<unknown>) {
  const router = useRouter()
  const { aloneOf, makingOf } = useOneAtATime()
  /** A test that uses production is asked about, with what the server says it uses. That takes a
   * moment, after which nobody knows any more what was pressed (`by`): it has the focus after. */
  const asking = shallowRef<{ one: Profile; asks: string[]; by: HTMLElement | null } | null>(null)
  function unask(): void {
    const by = asking.value?.by
    asking.value = null
    void nextTick(() => { focusIfLost(by) })
  }

  async function test(one: Profile, confirmed?: string[]): Promise<void> {
    const by = asking.value?.by ?? openedBy()
    unask()
    const there = level()
    const key = keyOf(there, one.name)
    if (testing.has(key)) return
    testing.add(key)
    try {
      const body = { params: { name: one.name }, once: crypto.randomUUID(), confirmed }
      const { asks, problems: [problem], started } = await post<Begun>(inLevel(there, 'commands', 'vault.test', 'start'), body)
      if (asks.length) {
        asking.value = { one, asks, by }
        return
      }
      if (problem || !started) return tellFailure({ code: 'INVALID_PARAMS', message: problem?.message ?? 'the test was not started', hint: problem?.hint }, undefined, awayFrom(there, 'the test of a profile was not started.', whyIn(there)))
      sayTested(there, one, await follow(there, started, ({ ended }) => ended))
    } catch (error) {
      tellFailure(failureOf(error))
    } finally {
      testing.delete(key)
      await then()
    }
  }
  function sayTested(there: string, one: Profile, now: Started): void {
    const { run_id: run, warnings, report } = now
    const name = visible(one.name)
    const act = run ? openRun(router, there, run) : undefined
    const error = failureIn(now)
    if (error) tellFailure({ code: error.code, message: `${name} failed its test (${error.code}): ${error.message}`, hint: error.hint }, act, awayFrom(there, 'the test of a profile failed.', whyIn(there)))
    else if (report?.ok === false) tellFailure({ code: 'TEST_FAILED', message: `${name} failed its test: its platform says no`, hint: 'Its run has what the platform said.' }, act, awayFrom(there, 'the test of a profile failed.', whyIn(there)))
    else tell(`${name} is good: it ${{ set: 'logged in and ', needs_none: 'opened and ' }[one.secret as string] ?? ''}answered`, { act, warnings, on: awayFrom(there, 'the test of a profile went well.') })
  }

  /** Put its secret on the clipboard of the computer that the console runs on, which is this one. Of two that
   * are pressed quickly, it holds the second. */
  const copy = (one: Profile) => aloneOf(one.name, async () => {
    const there = level()
    let said: Copied | undefined
    const done = await attempt(async () => (said = await post<Copied>(inVault(there, 'profile', one.name, 'copy'))), (failure) => {
      tellFailure(failure)
      if (failure.code === 'CLIPBOARD_UNSURE') unsure(there, one.name)
    })
    if (done && said) took(there, said, openRun(router, there, said.run_id), isProd(one))
  })

  /** Whether it was archived: its name has no profile then. Its secret goes with it, so nothing brings
   * it back. Its id says which one is meant: this page may be older than what has the name now. */
  const archive = (one: Profile) => aloneOf(one.name, async () => {
    const there = level()
    let said: (Changed & Told) | undefined
    const done = await attempt(async () => (said = await post<Changed & Told>(inVault(there, 'profile', one.name, 'archive'), { id: one.id })))
    if (done && said) {
      const left = warningsIn(said).some(({ code }) => code === 'SECRET_NOT_DELETED')
      const secret = one.secret === 'set' && !left ? '; its secret is deleted from the OS keyring' : ''
      changed(`Archived ${visible(said.name)}${secret}`, takenBack(there, said), { act: openRun(router, there, said.run_id) })
    } else await then()
    return done
  })

  /** Add a profile, or change one (`was`); says so, and gives why it was not done. Its form shows what
   * there is now, as it closes first. `over`: what another page or a terminal had changed that this was typed over. */
  async function keep(given: object, was: Profile | null, over = ''): Promise<Changed | Failure> {
    const there = level()
    let said: Changed
    try {
      said = await post<Changed>(was ? inVault(there, 'profile', was.name, 'edit') : inVault(there), given)
    } catch (error) {
      return failureOf(error)
    }
    const name = visible(said.name)
    const act = openRun(router, there, said.run_id)
    const warnings = warningsIn(said)
    if (was) tell(`Saved ${name}. ${over && `It was changed meanwhile: ${over}. `}Test it to see that it still answers`, { act, warnings, on: awayFrom(there, 'a profile was saved.') })
    else tell(`Added ${name}${said.has_secret === false ? ', with no secret: give it one if it needs one' : '. Test it to see that it answers'}`, { act, warnings, on: awayFrom(there, 'a profile was added.') })
    return said
  }
  return { test, asking, unask, copy, archive, keep, makingOf }
}
