// The names of the lakes' tables, each with its columns, for a box over the lakes to offer. The console
// reads them in the lakes themselves, some at a time (`toft.console.columns`), and says all of them in one
// answer: no letter that is typed asks for anything.
import { computed, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import type { LakeTable } from '../../editor/names'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { many, number } from '../lakes/words'

export interface LakeNames {
  /** What the tables are; the same as before when the page has them (`same`). */
  mark: string
  same?: true
  tables?: LakeTable[]
  /** Tables whose columns are still to be read; null while nobody knows how many there are. */
  left: number | null
  /** Those that can't be read, and those that have more columns than there is room for. */
  lost: number
  over: number
}
const [SOON, LATER] = [1000, 30_000]

/** Those of `level`, asked for while `isOn`: that its box is over the lakes. */
export function useLakeNames(level: string, isOn: () => boolean) {
  const tables = shallowRef<readonly LakeTable[]>([])
  const told = shallowRef<LakeNames | null>(null)
  const isReading = () => told.value?.left !== 0
  const { failure } = usePoll<LakeNames | null>({
    ask: async (signal) => (isOn() ? get<LakeNames>(inLevel(level, 'scratch', 'names'), { mark: told.value?.mark }, signal) : null),
    got(answer) {
      if (!answer) return
      told.value = answer
      if (answer.tables) tables.value = answer.tables
    },
    every: () => (!isOn() ? null : isReading() ? SOON : LATER),
    soon: isReading,
    whenShown: true,
    key: isOn,
    own: 'failure',
  })
  /** What the box offers, in a line. */
  const says = computed(() => {
    const { length } = tables.value
    const { left = null, lost = 0, over = 0 } = told.value ?? {}
    if (failure.value) return `${length ? `Names of ${many(length, 'lake table')}, and what` : 'What'} is new in the lakes can’t be read now: ${visible(failure.value.message)}`
    if (left === null) return 'Reading the names of the lake tables…'
    if (left) return `Reading names: ${number(Math.max(length - left, 0))} of ${number(length)}`
    if (!length) return 'There is no lake table yet: SQL words, and the names in the text'
    return `Names of ${many(length, 'lake table')}${lost + over ? `, ${number(lost + over)} of them without columns` : ''}`
  })
  return { tables, says }
}
