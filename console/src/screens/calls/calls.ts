// The calls about one thing, a project or a runtime, on its page: those that were started here, and
// those that run history says still go on. They are in the memory of the browser's page, so that who
// leaves and comes back finds each as it is by then; after a reload history has those that run.
import { computed, ref, type ShallowRef, shallowRef, watch } from 'vue'
import { Failure, failureOf, get, inLevel, type Issue, post } from '../../api'
import { usePoll } from '../../poll'
import { wentWell } from '../../status'
import type { Run, RunRow } from '../runs/shapes'
import type { Begun, Started } from '../search/form'
import { awaited, followAt, make, runs as goesOn } from '../search/started'

export interface Ended { status: string; errors: Issue[]; warnings: Issue[]; report: Record<string, unknown> | null }
export interface Call {
  key: string
  operation: string
  /** What it does, in the page's words. */
  says: string
  /** The call as the console knows it; null for one that run history told of. */
  started: string | null
  /** Its run, once it is known. */
  run_id: string | null
  at: string
  /** It waited for a program by now, which a cancel ends: between two of them it still counts. */
  stops: boolean
  /** What came of it; null while it goes on. */
  ended: Ended | null
  /** Told once it ended well. */
  well?: () => void
}
/** What the calls are about, as run history has it: the name of a scope, say. */
export interface About { level: string; module: string; name: string }
type Params = Record<string, unknown>

const KEPT = 20 // that ended, of one thing
const all = new Map<string, ShallowRef<Call[]>>()
/** Nothing was started: for a test, as each has a page of its own. */
export const forgetCalls = (): void => all.clear()
const callsOf = ({ level, module, name }: About): ShallowRef<Call[]> => {
  const key = JSON.stringify([level, module, name])
  const calls = all.get(key) ?? shallowRef<Call[]>([])
  all.set(key, calls)
  return calls
}
const failed = (error: Issue): Ended => ({ status: 'failed', errors: [error], warnings: [], report: null })
const endOf = ({ status, errors, warnings, report }: Started): Ended =>
  ({ status: status ?? (errors?.length ? 'failed' : 'success'), errors: errors ?? [], warnings, report: report ?? null })
const pastOf = ({ status, result }: Run): Ended =>
  ({ status, errors: result?.errors ?? [], warnings: result?.warnings ?? [], report: result?.report ?? null })

function change(calls: ShallowRef<Call[]>, key: string, to: Partial<Call>): void {
  calls.value = calls.value.map((call) => (call.key === key ? { ...call, ...to } : call))
}
const put = (calls: ShallowRef<Call[]>, key: string): void => { calls.value = calls.value.filter((call) => call.key !== key) }
/** Follow one that was started here to its end, also when its page is left meanwhile: a notice says
 * then how it ended. */
async function toItsEnd(level: string, calls: ShallowRef<Call[]>, key: string, started: string): Promise<void> {
  const [at, find] = [inLevel(level, 'started', started), () => calls.value.find((one) => one.key === key)]
  awaited.add(at)
  try {
    const now = await followAt<Started>(at, started, ({ ended }) => ended, {
      runs: goesOn, aside: true, told: () => undefined, // the shell says that the console gives no answer
      see: ({ run_id: run, can_cancel: stops = false }) => {
        const call = find()
        if (call && (run !== call.run_id || (stops && !call.stops))) change(calls, key, { run_id: run, stops: stops || call.stops })
      },
    })
    change(calls, key, { ended: endOf(now) })
    if (wentWell(find()?.ended?.status ?? '')) find()?.well?.()
  } catch { // the console does not say: whether it ran, and how it went, run history does
    if (find()?.run_id) change(calls, key, { started: null })
    else put(calls, key)
  } finally {
    awaited.delete(at)
  }
}

/** Start a call. What it `asks` first is given back in place of a start, unless `said` answers that;
 * one of tier S2 asks once more then. */
async function start(level: string, operation: string, params: Params, said: string[]): Promise<Begun> {
  const at = inLevel(level, 'commands', operation, 'start')
  const begun = await post<Begun>(at, { params, once: crypto.randomUUID(), confirmed: said.length ? said : undefined })
  const [problem] = begun.problems
  if (problem) throw new Failure({ code: 'INVALID_PARAMS', message: `${problem.field}: ${problem.message}`, hint: problem.hint, level })
  return begun
}

/** The calls of a page. `went`: one of them ended, so that what the page shows may have changed. */
export function useCalls(about: About, went: () => void) {
  const { level, module, name } = about
  const calls = callsOf(about)
  const going = computed(() => calls.value.filter(({ ended }) => !ended))

  watch(calls, (now, was) => {
    if (now.some(({ key, ended }) => ended && was.some((one) => one.key === key && !one.ended))) went()
  })
  function add(call: Pick<Call, 'operation' | 'says'> & Partial<Call>): Call {
    const one: Call = { key: crypto.randomUUID(), started: null, run_id: null, at: new Date().toISOString(), stops: false, ended: null, ...call }
    let over = 0
    calls.value = [one, ...calls.value].filter(({ ended }) => !ended || ++over <= KEPT)
    return one
  }

  /** Those that go on and that the console does not follow for its pages: run history says how. */
  const past = computed(() => going.value.filter(({ started, run_id: run }) => !started && run))
  const { failure: lost } = usePoll<{ key: string; now: Run }[]>({
    ask: (signal) => Promise.all(past.value.map(async ({ key, run_id: run }) => ({ key, now: await get<Run>(inLevel(level, 'runs', run ?? ''), {}, signal) }))),
    got: (said) => {
      for (const { key, now } of said) {
        const call = calls.value.find((one) => one.key === key)
        if (!call || call.ended) continue
        if (now.can_cancel && !call.stops) change(calls, key, { stops: true })
        if (now.status !== 'running') change(calls, key, { ended: pastOf(now) })
      }
    },
    every: () => (past.value.length ? 2000 : null),
    soon: () => true,
    key: () => past.value.map(({ key }) => key).join(),
    own: 'all', // each call says its own
  })

  /** Those that only look: they are in no list, though run history has them. */
  const looking = shallowRef<string[]>([])
  usePoll<{ runs: RunRow[] }>({
    ask: (signal) => get(inLevel(level, 'runs', 'about'), { module, name }, signal),
    got: ({ runs }) => {
      const running = runs.filter(({ status }) => status === 'running')
      for (const { run_id: run, operation, started_at: at } of running.reverse()) {
        const known = calls.value.some((call) => call.run_id === run || (!call.ended && !call.run_id && call.operation === operation))
        if (!known && !looking.value.includes(operation)) add({ key: run, operation, says: operation, run_id: run, at })
      }
    },
    every: () => (going.value.length ? 3000 : 10_000),
    whenShown: true,
  })

  const beginning = ref<string[]>([])
  /** Why `operation` is not started now: it runs already. */
  const busy = (operation: string): string | null =>
    (beginning.value.includes(operation) ? 'It is being started' : going.value.some((call) => call.operation === operation) ? 'It is running: see below' : null)
  /** Start one, and show how it goes. What it asks first comes back, and nothing is started: it is
   * started with that as `said`. */
  async function begin(operation: string, params: Params, says: string, said: string[] = []): Promise<string[]> {
    if (busy(operation)) return []
    beginning.value = [...beginning.value, operation]
    try {
      const { started, asks } = await start(level, operation, params, said)
      if (started) follow(started, operation, says)
      return asks
    } catch (error) {
      add({ operation, says, ended: failed(failureOf(error)) })
      return []
    } finally {
      beginning.value = beginning.value.filter((one) => one !== operation)
    }
  }
  /** Show how a call goes that a form of the page started. */
  function follow(started: string, operation: string, says: string, well?: () => void): void {
    void toItsEnd(level, calls, add({ started, operation, says, well }).key, started)
  }
  /** What `operation` would do: its dry run, which is a run too, and no call to follow. */
  async function look(operation: string, params: Params): Promise<Ended> {
    looking.value = [...looking.value, operation]
    try {
      return endOf(await make(level, operation, { ...params, dry_run: true }))
    } finally {
      looking.value = looking.value.filter((one) => one !== operation)
    }
  }
  return { level, calls, going, lost, busy, begin, follow, look, put: (key: string) => put(calls, key) }
}
export type Calls = ReturnType<typeof useCalls>
