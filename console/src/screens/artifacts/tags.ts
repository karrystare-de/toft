// The tags to narrow by, of the artifacts list and of Search: any of them, all at once.
import { computed } from 'vue'
import { tagsOf } from './filters'

const SHOWN = 12

/** `picked` is the filter as the address has it, `used` the tags there are, the most used first. */
export function useTags(picked: () => string, used: () => string[], pick: (tags: string) => unknown) {
  const on = computed(() => tagsOf(picked()))
  /** Those that are picked, then the most used. */
  const chips = computed(() => [...new Set([...on.value, ...used()])].slice(0, Math.max(SHOWN, on.value.length)))
  const toggle = (tag: string) =>
    void pick((on.value.includes(tag) ? on.value.filter((one) => one !== tag) : [...on.value, tag]).join(','))
  return { on, chips, toggle }
}
