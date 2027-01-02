// The tenants there are, and the two changes of one that the list and its page both make.
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { type Router, useRouter } from 'vue-router'
import { LEVELS } from '../../acts'
import { type Failure, failureOf, get, post } from '../../api'
import { useOneAtATime } from '../../changes'
import { labelOf, levelNamed, loadStart, pageIn, start } from '../../levels'
import { attempt, changed, NAMES_NOTHING, nextAct, tell } from '../../notices'
import { usePoll } from '../../poll'
import { many } from '../../text'
import { takenBack, type Told } from '../../undos'
import { useKept } from '../../visits'
import type { Changed, Coloured, Coming, NewNames, Tenant } from './shapes'

/** The address of something about the tenants, which is in no level: `ofTenants('acme', 'archive')`. */
export const ofTenants = (...path: string[]): string => ['/api/tenants', ...path.map(encodeURIComponent)].join('/')

/** The most characters of a display name. One kept from before there was a limit is cut to it. */
const CALLED_MAX = 200
/** What a tenant is called: its display name, or its name. */
export const calledOf = ({ name, display_name }: Pick<Tenant, 'name' | 'display_name'>): string => {
  const marks = [...(display_name ?? labelOf(name))]
  return marks.length > CALLED_MAX ? `${marks.slice(0, CALLED_MAX).join('')}…` : marks.join('')
}
export const isActive = ({ status }: Pick<Tenant, 'status'>): boolean => status === 'active'
export const counted = (n: number, one: string): string => (n ? many(n, one) : `no ${one}s`)
export const wordsOf = ({ personal, word_count }: Tenant): string => {
  if (personal) return 'none: nothing leaves it'
  return word_count ? counted(word_count, 'word') : 'no words yet'
}

/** Every tenant and personal, asked again now and then. `read` asks at once; `now` has the shell
 * see the levels as they are too: a tenant that was made has its place in the switcher. */
export function useTenants() {
  const tenants = shallowRef<Tenant[] | null>(null)
  const next = shallowRef<Coming | null>(null)
  useKept('tenants', tenants)
  const poll = usePoll<{ tenants: Tenant[]; next: Coming | null }>({
    ask: (signal) => get(ofTenants(), {}, signal),
    got: (answer) => { [tenants.value, next.value] = [answer.tenants, answer.next] },
    every: () => 15_000,
  })
  async function now(): Promise<void> {
    const levels = loadStart().then((answer) => { start.value = answer })
    // one that got no answer is asked again soon by the shell, which says so
    await Promise.allSettled([poll.now(), levels])
  }
  return { tenants, next, now, read: poll.now, failure: poll.failure }
}

/** What opens a tenant's run, from a notice: in the tenant, whose history has it. */
export const openRun = (router: Router, name: string, runId: string) =>
  (nextAct('Open the run', () => router.push(pageIn(name, 'runs', runId))))

/** What opens a level: the key of its number, to nine. */
export const opensIt = (number: number): string => (LEVELS[number - 1] ? `Alt+${number} opens it.` : 'Ctrl+K opens it: the keys end at 9.')

/** The form of a new tenant. `adding`: which one is open, by its number: 0 is none. `now` has the page and the
 * shell see what there is. */
export function useNewTenant(now: () => Promise<unknown>) {
  const router = useRouter()
  const adding = ref(0)
  let forms = 0
  let left = false
  let looked: Promise<unknown> = Promise.resolve() // for what there is since one was made
  onBeforeUnmount(() => { left = true })
  /** Make it and say so, wherever the reader is by then. Gives why it was not made. */
  async function make(given: NewNames): Promise<Failure | true> {
    let made: Changed & Told
    try {
      made = await post<Changed & Told>(ofTenants(), given)
    } catch (error) {
      return failureOf(error)
    }
    changed(`Made ${made.name}: ${made.colour}, number ${made.number}`, takenBack(null, made), { hint: opensIt(made.number), act: openRun(router, made.name, made.run_id) })
    looked = now()
    return true
  }
  /** Its day opens for one who waited for it at the form: it says what to do first. */
  async function opens(name: string): Promise<void> {
    await looked
    // not to a level that the shell has not heard of: it would say that there is none
    if (!adding.value && !left && levelNamed(name)) await router.push(pageIn(name, 'today'))
  }
  return { adding, add: () => { adding.value = forms += 1 }, make, opens }
}

/** Archive a tenant, or bring it back, each the other's Undo, or give it another colour; `then` shows
 * what there is now. */
export function useTenantChanges(then: () => Promise<unknown>) {
  const router = useRouter()
  const { aloneOf, makingOf } = useOneAtATime()
  const ask = (name: string, act: 'archive' | 'unarchive') => post<Changed & Told>(ofTenants(name, act))
  const make = async (tenant: Tenant, act: 'archive' | 'unarchive'): Promise<void> => {
    const [name, called] = [tenant.name, calledOf(tenant)]
    let answer: (Changed & Told) | undefined
    const done = await attempt(async () => (answer = await ask(name, act)))
    if (done && answer?.already) tell(act === 'archive' ? `${called} was archived already` : `${called} was active already`, { on: NAMES_NOTHING })
    else if (done && answer) {
      changed(act === 'archive' ? `Archived ${called}` : `${called} is active again`, takenBack(null, answer, then), { act: openRun(router, name, answer.run_id) })
    }
    await then()
  }
  const paint = async (tenant: Tenant, colour: string): Promise<void> => {
    let answer: (Coloured & Told) | undefined
    const done = await attempt(async () => (answer = await post<Coloured & Told>(ofTenants(tenant.name, 'colour'), { colour })))
    if (done && answer && !answer.changed) tell(`${calledOf(tenant)} is ${colour} already`, { on: NAMES_NOTHING })
    else if (done && answer) {
      const other = answer.swapped_with
      changed(`Coloured ${calledOf(tenant)} ${colour}${other ? `, and ${other} ${answer.was}` : ''}`, takenBack(null, answer, then), { hint: 'Open tabs change at once.' })
    }
    await then()
  }
  return {
    makingOf,
    archive: (tenant: Tenant) => aloneOf(tenant.name, () => make(tenant, 'archive')),
    paint: (tenant: Tenant, colour: string) => aloneOf(tenant.name, () => paint(tenant, colour)),
    bringBack: (tenant: Tenant) => aloneOf(tenant.name, () => make(tenant, 'unarchive')),
  }
}

/** The tenants in their groups, and a line that says how many there are. */
export function useGroups(tenants: () => Tenant[] | null) {
  const all = computed(() => tenants() ?? [])
  const active = computed(() => all.value.filter((one) => !one.personal && isActive(one)))
  const archived = computed(() => all.value.filter((one) => !one.personal && !isActive(one)))
  const mine = computed(() => all.value.filter((one) => one.personal))
  const line = computed(() => {
    const bare = active.value.filter((one) => !one.word_count).length
    return [
      active.value.length ? counted(active.value.length, 'active tenant') : 'No active tenant',
      archived.value.length ? `, ${archived.value.length} finished and archived` : '',
      mine.value.length ? ', and your own level.' : '.',
      bare ? ` ${bare} ${bare === 1 ? 'has' : 'have'} no words yet for promote to look for.` : '',
    ].join('')
  })
  return { active, archived, mine, line }
}
