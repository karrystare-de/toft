// How long a run that runs now usually takes, on a page that follows it without the run's own answer.
import { type Ref, ref, watch } from 'vue'
import { get, inLevel } from '../../api'
import { visible } from '../../text'
import type { Run } from './shapes'

const SOON = 2000 // ms: most runs have ended by then, and nobody asks how long they take
export const usuallyTakes = (usual: string | undefined): string => (usual ? `It usually takes ${visible(usual)}.` : '')

/** `It usually takes 8m02s.`, of the `run` that runs; '' when that can't be said, or none does. */
export function useUsual(level: () => string, run: () => string | null | undefined): Ref<string> {
  const said = ref('')
  watch(run, (id, _, clean) => {
    said.value = ''
    if (!id) return
    let over = false
    const timer = window.setTimeout(async () => {
      try {
        const { usually_takes: usual } = await get<Run>(inLevel(level(), 'runs', id))
        if (!over) said.value = usuallyTakes(usual)
      } catch {
        // the page says how the run goes without it, and what is wrong with the level
      }
    }, SOON)
    clean(() => { over = true; clearTimeout(timer) })
  }, { immediate: true })
  return said
}
