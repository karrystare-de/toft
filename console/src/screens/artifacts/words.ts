// What the menus of artifacts list: their types, the stages in their order, the types of links.
import { type ShallowRef, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import type { Words } from './shapes'

/** The words of a level, asked for once; none until they come. */
export function useWords(level: string): ShallowRef<Words> {
  const words = shallowRef<Words>({ types: [], stages: [], links: [] })
  usePoll<Words>({
    ask: (signal) => get(inLevel(level, 'artifacts', 'words'), {}, signal),
    got: (answer) => { words.value = answer },
    every: () => null,
  })
  return words
}
