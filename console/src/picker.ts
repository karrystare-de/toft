// One of a list that the arrows move in while the focus stays in its text field (a combobox):
// Ctrl+K, and where an artifact is picked.
import { computed, nextTick, ref, useId, watch } from 'vue'

/** `picks` are what can be picked now; `ready` says whether all that may come before them is
 * there. Until it is, none is marked but the one the arrows picked: what is marked is what Enter
 * takes, and it never becomes another by itself. One that is `quiet` only the arrows mark. */
export function usePicker<Pick extends { key: string; quiet?: boolean }>(picks: () => Pick[], ready: () => boolean) {
  const id = useId()
  /** The one the arrows picked: it stays the picked one while the list changes around it. */
  const chosen = ref<string | null>(null)
  const at = computed(() => {
    const found = picks().findIndex((pick) => pick.key === chosen.value)
    return found < 0 && chosen.value === null && ready() ? picks().findIndex((pick) => !pick.quiet) : found
  })
  const active = computed(() => picks()[at.value])
  function optionId(pick: Pick | undefined): string | undefined {
    const place = pick ? picks().indexOf(pick) : -1
    return place < 0 ? undefined : `${id}-${place}`
  }
  const reveal = () => document.getElementById(optionId(active.value) ?? '')?.scrollIntoView?.({ block: 'nearest' })
  watch(picks, () => { if (chosen.value !== null) reveal() }, { flush: 'post' })

  async function move(step: 1 | -1): Promise<void> {
    const { length } = picks()
    if (!length) return
    const from = at.value < 0 && step < 0 ? 0 : at.value // up from none is the last
    chosen.value = picks()[(from + step + length) % length]?.key ?? null
    await nextTick()
    reveal()
  }
  return { id, chosen, active, optionId, move }
}
