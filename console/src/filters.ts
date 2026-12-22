// The filters of a list screen, kept in the page's address: back, forward and a reload bring
// them back, and each one picked is a step back.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const PAUSE = 300 // ms without typing, before typed text is asked for

/** The filters `names` of a page, each '' when it is not set. The address may hold any text for
 * one: what it holds is the server's to refuse. */
export function useFilters<Name extends string>(names: readonly Name[]) {
  type Filters = Record<Name, string>
  const route = useRoute()
  const router = useRouter()
  const given = (name: string) => {
    const value = route.query[name]
    return (Array.isArray(value) ? value[0] : value) ?? ''
  }
  const filters = computed(() => Object.fromEntries(names.map((name) => [name, given(name)])) as Filters)
  const filtered = computed(() => names.some((name) => filters.value[name]))

  function pick(picked: Partial<Filters>, how: 'push' | 'replace' = 'push') {
    const set = Object.entries({ ...filters.value, ...picked }).filter(([, value]) => value)
    return router[how]({ query: Object.fromEntries(set) as Record<string, string> })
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
