// The names of the lakes' tables, each with its columns, for a box over the lakes to offer. The console
// reads them in the lakes themselves, some at a time (`toft.console.columns`), and says all of them in one
// answer: no letter that is typed asks for anything.
import { computed, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import type { LakeTable } from '../../editor/names'
import { untilNextLook, usePoll } from '../../poll'
import { visible } from '../../text'
import { many, number } from '../lakes/words'
import type { LakeNames } from './shapes'

const [SOON, LATER] = [1000, 30_000]

/** Those of `level`, asked for while `isOn`: that its box is over the lakes. */
export function useLakeNames(level: string, isOn: () => boolean) {
  const tables = shallowRef<readonly LakeTable[]>([])
  const told = shallowRef<LakeNames | null>(null)
  const isReading = () => told.value?.left !== 0
  function take(answer: LakeNames): void {
    told.value = answer
    if (!answer.tables) return
    // while they are read the names come alone: what the page knows of a table stays until all are read
    const known = answer.left ? new Map(tables.value.map((table) => [`${table.lake}.${table.name}`, table])) : null
    tables.value = answer.tables.map((table) => known?.get(`${table.lake}.${table.name}`) ?? table)
  }
  const { failure } = usePoll<LakeNames | null>({
    async ask(signal) {
      if (!isOn()) return null
      for (;;) {
        const answer = await get<LakeNames>(inLevel(level, 'scratch', 'names'), { mark: told.value?.mark }, signal)
        if (answer.left === 0 || signal.aborted || document.hidden) return answer
        take(answer)
        await untilNextLook(signal)
      }
    },
    got: (answer) => { if (answer) take(answer) },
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
    if (failure.value) {
      const { message, hint } = failure.value
      return visible(`${length ? `Names of ${many(length, 'lake table')}, and what` : 'What'} is new in the lakes can’t be read now: ${message}${hint ? `. ${hint}` : ''}`)
    }
    if (left === null) return 'Reading the names of the lake tables…'
    if (left) return `Reading names: ${number(Math.max(length - left, 0))} of ${number(length)}`
    if (!length) return 'There is no lake table yet: SQL words, and the names in the text'
    return `Names of ${many(length, 'lake table')}${lost + over ? `, ${number(lost + over)} of them without columns` : ''}`
  })
  return { tables, says }
}
