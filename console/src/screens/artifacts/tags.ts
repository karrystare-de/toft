// The tags to narrow by, of the artifacts list and of Search: any of them, all at once.
import { computed, ref } from 'vue'
import { tagsOf } from './filters'

const SHOWN = 12 // until the others are asked for

/** `picked` is the filter as the address has it, `used` the tags there are, the most used first. */
export function useTags(picked: () => string, used: () => string[], pick: (tags: string) => unknown) {
  const on = computed(() => tagsOf(picked()))
  const all = computed(() => [...new Set([...on.value, ...used()])])
  const whole = ref(false)
  const shown = computed(() => (whole.value ? all.value.length : Math.max(SHOWN, on.value.length)))
  /** Those that are picked, then the most used; or all of them by name, as nobody finds one in many by its use. */
  const chips = computed(() => (whole.value ? [...all.value].sort((one, other) => one.localeCompare(other)) : all.value.slice(0, shown.value)))
  /** How many wait for who asks for them. */
  const more = computed(() => all.value.length - Math.max(SHOWN, on.value.length))
  const toggle = (tag: string) =>
    void pick((on.value.includes(tag) ? on.value.filter((one) => one !== tag) : [...on.value, tag]).join(','))
  return { on, chips, more, whole, toggle, turn: () => { whole.value = !whole.value } }
}
