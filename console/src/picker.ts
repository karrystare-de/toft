// One of a list that the arrows move in while the focus stays in its text field (a combobox):
// Ctrl+K, and where an artifact is picked.
import { computed, type ComputedRef, nextTick, ref, useId } from 'vue'

export function usePicker<Pick extends { key: string }>(picks: ComputedRef<Pick[]>) {
  const id = useId()
  /** The one the arrows picked; none until they do, and then the first is what Enter takes. It
   * stays the picked one while the list changes around it. */
  const chosen = ref<string | null>(null)
  const at = computed(() => Math.max(0, picks.value.findIndex((pick) => pick.key === chosen.value)))
  const active = computed(() => picks.value[at.value])
  const optionId = (pick: Pick | undefined) => (pick ? `${id}-${picks.value.indexOf(pick)}` : undefined)

  async function move(step: number): Promise<void> {
    const { length } = picks.value
    if (!length) return
    chosen.value = picks.value[(at.value + step + length) % length]?.key ?? null
    await nextTick()
    document.getElementById(optionId(active.value) ?? '')?.scrollIntoView?.({ block: 'nearest' })
  }
  return { id, chosen, active, optionId, move }
}
