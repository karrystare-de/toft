// The numbers of every level, for Global and for Tenants and settings: asked for all at once, and
// what the files take after that, one level at a time.
import { computed, shallowRef } from 'vue'
import { failureOf, get } from '../../api'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import type { Held, Numbers, Stretch, Unread } from './shapes'

/** Where the server answers of all levels. */
export const ofGlobal = (...path: string[]): string => ['/api/global', ...path.map(encodeURIComponent)].join('/')
const EVERY = 60_000 // ms: they change by the day, and asking reads every level
const SIZES_EVERY = 10 * 60_000 // it reads every folder
const SOON = 15_000 // when one could not be told
/** What passes by itself: another program has a catalog, or the level is being restored. */
const PASSING = new Set(['CATALOG_BUSY', 'LEVEL_BEING_RESTORED'])
const isPassing = ({ unread }: Numbers): boolean => unread.some(({ code }) => PASSING.has(code))

/** The numbers of the levels, with the sizes of those that `sizedOf` names (null: of none) as they
 * come. `one`: the page is of that one alone, so what can't be read of the others is not said on it;
 * of that one it is, with its sizes. */
export function useNumbers(sizedOf: (numbers: Numbers | null) => string[] | null, { one }: { one?: true } = {}) {
  const quick = shallowRef<Numbers | null>(null)
  const sized = () => sizedOf(quick.value)
  const sizes = shallowRef<Record<string, { told: Numbers; asked: number }>>({}) // `asked` 0: to be asked again soon
  useKept('numbers', quick)
  useKept('sizes', sizes)
  const { failure } = usePoll<Numbers>({
    ask: (signal) => get(ofGlobal(), {}, signal),
    got: (answer) => { quick.value = answer },
    every: () => (quick.value && isPassing(quick.value) ? SOON : EVERY),
    own: one && 'all',
  })
  usePoll({
    ask: async (signal) => {
      let failed: unknown
      for (const name of sized() ?? []) {
        if (Date.now() - (sizes.value[name]?.asked ?? 0) < SIZES_EVERY - EVERY) continue // it is there from before
        try {
          const told = await get<Numbers>(ofGlobal('levels', name), {}, signal)
          sizes.value = { ...sizes.value, [name]: { told, asked: isPassing(told) ? 0 : Date.now() } }
        } catch (error) {
          if (signal.aborted) return
          failed ??= error // the others are asked all the same
        }
      }
      if (failed) throw failureOf(failed)
    },
    got: () => undefined,
    every: () => {
      const names = sized()
      return names && (names.every((name) => sizes.value[name]?.asked) ? SIZES_EVERY : SOON)
    },
    key: () => sized()?.join('/') ?? '', // no level's name has one
  })
  const numbers = computed(() => {
    const told = Object.values(sizes.value).map((some) => some.told)
    const all = quick.value ?? (one && told[0]) // of the one that the page is of, its own answer says it all
    return all ? withSizes(all, told) : null
  })
  return { numbers, failure }
}

const keyOf = ({ level, module, code }: Unread) => `${level}/${module ?? ''}/${code}`
const at = ({ level, by, begins }: Stretch) => `${level}/${by}/${begins}`
/** The numbers with what the `sized` answers know besides, and what of that can't be read. */
export function withSizes(numbers: Numbers, sized: Numbers[]): Numbers {
  const held = new Map(sized.flatMap(({ levels }) => levels).map((one) => [one.name, one]))
  const grown = new Map(sized.flatMap(({ trends }) => trends).map((one) => [at(one), one]))
  const known = new Set(numbers.unread.map(keyOf))
  return {
    ...numbers,
    unread: [...numbers.unread, ...sized.flatMap(({ unread }) => unread).filter((one) => !known.has(keyOf(one)))],
    levels: numbers.levels.map((one) => {
      const more = held.get(one.name)
      return more ? { ...one, bytes: more.bytes, size: more.size, lake_bytes: more.lake_bytes, unread_folders: more.unread_folders } : one
    }),
    trends: numbers.trends.map((one) => {
      const more = grown.get(at(one))
      return more ? { ...one, lake_size: more.lake_size, lake_growth: more.lake_growth } : one
    }),
  }
}

/** Whether that part of a level can't be read, so that nothing said of it is a no. */
export const isUnread = (unread: Unread[], level: string, module?: string): boolean =>
  unread.some((one) => one.level === level && (one.module === null || module === undefined || one.module === module))
export const heldBy = (numbers: Numbers | null, name: string): Held | undefined =>
  numbers?.levels.find((one) => one.name === name)
