// The filters of a list screen, kept in the page's address: back, forward and a reload bring
// them back, and each one picked is a step back. So does the text a search looks for, which is
// kept beside the address (`looking.ts`).
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { lookedForIn } from './looking'

const PAUSE = 300 // ms without typing, before typed text is asked for

/** The filters `names` of a page, each '' when it is not set. The address may hold any text for
 * one: what it holds is the server's to refuse. With `search`, its `text` is in no address. */
export function useFilters<Name extends string>(names: readonly Name[], { search = false } = {}) {
  type Filters = Record<Name, string>
  const route = useRoute()
  const router = useRouter()
  const given = (name: string) => {
    if (search && name === 'text') return router.currentRoute.value && lookedForIn(router)
    const value = route.query[name]
    return (Array.isArray(value) ? value[0] : value) ?? ''
  }
  const filters = computed(() => Object.fromEntries(names.map((name) => [name, given(name)])) as Filters)
  const filtered = computed(() => names.some((name) => filters.value[name]))

  function pick(picked: Partial<Filters>, how: 'push' | 'replace' = 'push') {
    const all: Record<string, string> = { ...filters.value, ...picked }
    const set = Object.entries(all).filter(([name, value]) => value && !(search && name === 'text'))
    const query = Object.fromEntries(set)
    if (!search) return router[how]({ query })
    if (names.every((name) => all[name] === filters.value[name])) return undefined
    return router[how]({ query, state: { text: all.text }, force: true })
  }
  const drops: (() => void)[] = [] // what is typed and not asked for yet
  function clear() {
    for (const drop of drops) drop()
    return router.push({ query: {} })
  }
  /** One filter, to read and to set. */
  const one = (name: Name) =>
    computed({
      get: () => filters.value[name],
      set: (value: string) => void pick({ [name]: value } as Partial<Filters>),
    })
  /** The text of a field that sets a filter once its reader pauses. All they type is one step
   * back. */
  function typing(name: Name) {
    const typed = ref(filters.value[name])
    let timer: number | undefined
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
        timer = window.setTimeout(() => {
          void pick({ [name]: text.trim() } as Partial<Filters>, filters.value[name] ? 'replace' : 'push')
        }, PAUSE)
      },
    })
  }
  return { filters, filtered, pick, clear, one, typing }
}
