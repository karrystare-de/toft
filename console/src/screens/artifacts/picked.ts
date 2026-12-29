// An artifact that was picked in a form which was left, and is there again: it may have another name by now.
import { type Ref, ref, watch } from 'vue'
import { get, inLevel } from '../../api'
import type { Artifact } from './shapes'

/** An artifact as `ArtifactPicker.vue` gives it. */
export interface Picked { id: string; name: string; type: string; read_only: boolean }
/** Have the one that the form shows as it opens, and whenever it shows another (`turn`), called as it is now.
 * Whether that is being looked up: it is taken after that, as what is said of it then has its name. */
export function useNameNow(level: string, turn: () => number, picked: () => Picked | null): Ref<boolean> {
  const looking = ref(false)
  watch(turn, async () => {
    const one = picked()
    if (!one) return
    looking.value = true
    // one that is gone keeps the name it had: whoever takes it is told so by the server
    const now = await get<{ artifact: Artifact }>(inLevel(level, 'artifacts', one.id)).catch(() => null)
    looking.value = false
    if (now) one.name = now.artifact.name
  }, { immediate: true })
  return looking
}
