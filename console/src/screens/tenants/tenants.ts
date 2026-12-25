// The tenants there are, and the two changes of one that the list and its page both make.
import { computed, shallowRef } from 'vue'
import { type Router, useRouter } from 'vue-router'
import { get, post } from '../../api'
import { useOneAtATime } from '../../changes'
import { labelOf, loadStart, pageIn, start } from '../../levels'
import { attempt, changed, tell } from '../../notices'
import { usePoll } from '../../poll'
import { changedSince } from '../../undos'
import { useKept } from '../../visits'
import type { Changed, Tenant } from './shapes'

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
export const counted = (n: number, one: string): string => `${n || 'no'} ${one}${n === 1 ? '' : 's'}`
export const wordsOf = ({ personal, word_count }: Tenant): string => {
  if (personal) return 'none: nothing leaves it'
  return word_count ? counted(word_count, 'word') : 'no words yet'
}

/** Every tenant and personal, asked again now and then. `read` asks at once; `now` has the shell
 * see the levels as they are too: a tenant that was made has its place in the switcher. */
export function useTenants() {
  const tenants = shallowRef<Tenant[] | null>(null)
  useKept('tenants', tenants)
  const poll = usePoll<{ tenants: Tenant[] }>({
    ask: (signal) => get(ofTenants(), {}, signal),
    got: (answer) => { tenants.value = answer.tenants },
    every: () => 15_000,
  })
  async function now(): Promise<void> {
    const levels = loadStart().then((answer) => { start.value = answer })
    // one that got no answer is asked again soon by the shell, which says so
    await Promise.allSettled([poll.now(), levels])
  }
  return { tenants, now, read: poll.now, failure: poll.failure }
}

/** What opens a tenant's run, from a notice: in the tenant, whose history has it. */
export const openRun = (router: Router, name: string, runId: string) =>
  ({ label: 'Open the run', run: () => router.push(pageIn(name, 'runs', runId)) })

/** Archive a tenant, or bring it back, each the other's Undo; `then` shows what there is now. */
export function useArchiving(then: () => Promise<unknown>) {
  const router = useRouter()
  const { alone, making } = useOneAtATime()
  const ask = (name: string, act: 'archive' | 'unarchive') => post<Changed>(ofTenants(name, act))
  const make = async (tenant: Tenant, act: 'archive' | 'unarchive'): Promise<void> => {
    const [name, called] = [tenant.name, calledOf(tenant)]
    let answer: Changed | undefined
    const done = await attempt(async () => (answer = await ask(name, act)))
    if (done && answer?.already) tell(act === 'archive' ? `${called} was archived already` : `${called} was active already`)
    else if (done && answer) {
      const back = async () => {
        const { already } = await ask(name, act === 'archive' ? 'unarchive' : 'archive').finally(then)
        if (already) throw changedSince(act === 'archive' ? `${called} is active again` : `${called} was archived again`)
      }
      changed(act === 'archive' ? `Archived ${called}` : `${called} is active again`, { level: null, back }, openRun(router, name, answer.run_id))
    }
    await then()
  }
  return {
    making,
    archive: (tenant: Tenant) => alone(() => make(tenant, 'archive')),
    bringBack: (tenant: Tenant) => alone(() => make(tenant, 'unarchive')),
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
