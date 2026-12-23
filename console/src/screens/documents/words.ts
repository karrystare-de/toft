// What the console says once of all documents: their kinds, and when a version is kept.
import { type ShallowRef, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import type { Words } from './shapes'

/** The words of a level, asked for once; no kinds until they come. */
export function useDocumentWords(level: string): ShallowRef<Words> {
  const words = shallowRef<Words>({ kinds: [], settings: { version_after_s: 60, max_text_bytes: 10_000_000 } })
  usePoll<Words>({
    ask: (signal) => get(inLevel(level, 'documents', 'words'), {}, signal),
    got: (answer) => { words.value = answer },
    every: () => null,
  })
  return words
}
