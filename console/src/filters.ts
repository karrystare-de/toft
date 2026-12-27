// The filters of a list screen: back, forward and a reload bring them back, and each one is a step
// back. Those picked from a list are in the page's address, and those typed are beside it
// (`looking.ts`). The screen opens again with those picked (`asleft.ts`).
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { clearedOn, isLeaving, pickedOn, useAllShown } from './asleft'
import { useAsked } from './behind'
import { typedOn } from './looking'

const PAUSE = 300 // ms without typing, before typed text is asked for

/** The filters of a page, each '' when it is not set. The address may hold any text for one that is
 * `picked`: what it holds is the server's to refuse. One that is `typed` is in no address. */
export function useFilters<Picked extends string, Typed extends string = never>(picked: readonly Picked[], typed: readonly Typed[] = []) {
  type Name = Picked | Typed
  type Filters = Record<Name, string>
  const names: readonly Name[] = [...typed, ...picked]
  const route = useRoute()
  const router = useRouter()
  const given = (name: Picked) => {
    const value = route.query[name]
    return (Array.isArray(value) ? value[0] : value) ?? ''
  }
  const filters = computed(() => {
    const words = router.currentRoute.value ? typedOn(router) : {} // another with each step
    return Object.fromEntries([...typed.map((name) => [name, words[name] ?? '']), ...picked.map((name) => [name, given(name)])]) as Filters
  })
  /** What takes something away: neither an order nor a view does. */
  const narrow = () => clearedOn(route.path, names) as Name[]
  const filtered = computed(() => narrow().some((name) => filters.value[name]))
  /** The filters that are set and take something away, but for what is typed. */
  const narrowing = computed(() => picked.filter((name) => filters.value[name] && narrow().includes(name)))

  function pick(changed: Partial<Filters>, how: 'push' | 'replace' = 'push') {
    const all = { ...filters.value, ...changed }
    if (names.every((name) => all[name] === filters.value[name]) || isLeaving(router)) return undefined
    const set = (some: readonly Name[]) => Object.fromEntries(some.filter((name) => all[name]).map((name) => [name, all[name]]))
    return router[how]({ query: set(picked), state: { typed: set(typed), ...pickedOn(router, changed as Record<string, string>, all) }, force: true })
  }
  const drops: (() => void)[] = [] // what is typed and not asked for yet
  if (typed.length) useAllShown(router, () => { for (const drop of drops) drop() })
  /** Show all there is: an order and a view stay. */
  function clear() {
    for (const drop of drops) drop()
    return pick(Object.fromEntries(narrow().map((name) => [name, ''])) as Filters)
  }
  /** One filter, to read and to set. */
  const one = (name: Name) =>
    computed({
      get: () => filters.value[name],
      set: (value: string) => void pick({ [name]: value } as Partial<Filters>),
    })
  /** The text of a field that sets a filter once its reader pauses. All they type is one step
   * back. */
  function typing(name: Typed) {
    const typed = ref(filters.value[name])
    let timer: number | undefined
    const ask = () => pick({ [name]: typed.value.trim() } as Partial<Filters>, filters.value[name] ? 'replace' : 'push')
    useAsked({
      behind: () => typed.value.trim() !== filters.value[name],
      now: () => {
        clearTimeout(timer)
        void ask()
      },
    })
    function show(text: string) {
      clearTimeout(timer)
      typed.value = text
    }
    drops.push(() => show(''))
    onBeforeUnmount(() => clearTimeout(timer))
    watch(() => filters.value[name], (now) => { if (now !== typed.value.trim()) show(now) })
    return computed({
      get: () => typed.value,
      set: (text: string) => {
        show(text)
        timer = window.setTimeout(() => void ask(), PAUSE)
      },
    })
  }
  return { filters, filtered, narrowing, pick, clear, one, typing }
}
