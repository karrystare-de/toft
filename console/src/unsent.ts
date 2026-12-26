// A line that was typed in a page and not sent yet: who leaves the page, by whatever way, finds it there
// again. It is in the memory of the page that is open, as what was typed in a run form is
// (`screens/search/left.ts`), and never in the browser's storage.
import { onBeforeUnmount, ref, type Ref } from 'vue'
import { useRoute } from 'vue-router'

const kept = new Map<string, string>()
/** What was typed in the field `name` of this page when it was left; '' for nothing. */
export function useUnsent(name: string): Ref<string> {
  const key = `${useRoute().path} ${name}`
  const text = ref(kept.get(key) ?? '')
  onBeforeUnmount(() => {
    if (text.value.trim()) kept.set(key, text.value)
    else kept.delete(key)
  })
  return text
}
export const forgetUnsent = (): void => kept.clear()
