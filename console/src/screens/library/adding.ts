// What a form that adds files holds: each file with what adding it would do, which the server says
// again whenever a file or a title changes (`library/plan`).
import { computed, onBeforeUnmount, reactive, ref, shallowRef } from 'vue'
import { type Failure, failureOf, inLevel, type Issue, post } from '../../api'
import type { Coming } from './copying'
import type { Looked } from './shapes'
import { AT_ONCE, type Given, givenOf, weigh } from './weighing'

/** A file in the form. */
export interface Row extends Given {
  key: number
  /** Its path for people, when it is named by one. */
  path: string | null
  move: boolean
  /** What its reader said to its size; null while nobody asked. */
  yes: boolean | null
}
/** Why a row is not added: it is here, it can't be, or its reader said no. */
export type Out = 'here' | 'trash' | 'refused' | 'no'

const PAUSE = 300 // ms without typing, before a title is asked about
let keys = 0

export function outOf({ said, yes }: Row): Out | null {
  if (said?.there && !(said.there.missing && said.there.status !== 'trashed')) return said.there.status === 'trashed' ? 'trash' : 'here'
  if (said?.refused) return 'refused'
  return said?.asks && yes === false ? 'no' : null
}
/** Whether its file is what one of the library is missing, which gets it back. */
export const isBack = (row: Row): boolean => !!row.said?.there && !outOf(row)

/** Which file it is, for a form that is given it once more: its size, its name, and its path when it was named by one. */
export const fileOf = ({ name, bytes, path }: Pick<Row, 'name' | 'bytes' | 'path'>): string => [bytes, name, ...(path === null ? [] : [path])].join('/')
/** Whether both are one file, as far as can be told: one that is picked says no path. */
export const isOneFile = (one: string, other: string): boolean => one === other || one.startsWith(`${other}/`) || other.startsWith(`${one}/`)
export type Titles = Record<string, string>
/** By what the title is kept that was typed for a file: what `fileOf` calls it, or the same file otherwise named. */
export const keyIn = (titles: Titles, file: string): string | undefined => (file in titles ? file : Object.keys(titles).find((one) => isOneFile(one, file)))
export const titleIn = (titles: Titles, file: string): string | undefined => titles[keyIn(titles, file) ?? '']

/** `titled`: the title that its reader typed for a file before. */
export function useAdding(level: string, titled: (file: string) => string | undefined = () => undefined) {
  const rows = ref<Row[]>([])
  const limit = ref<number | null>(null) // bytes: above it a file asks first
  const failure = shallowRef<Failure | null>(null)
  const looking = ref(false)
  const over = ref(0) // files that did not fit in
  let asked: AbortController | undefined
  let timer: number | undefined
  let known: Promise<boolean> = Promise.resolve(true)
  onBeforeUnmount(() => { clearTimeout(timer); asked?.abort() })

  /** Ask what adding the files would do, as they are now; true once that is said of all. What was
   * asked before is dropped: its answer is of other titles. */
  function look(): Promise<boolean> {
    clearTimeout(timer)
    asked?.abort()
    const mine = (asked = new AbortController())
    const now = rows.value
    if (!now.length) return (known = Promise.resolve(true))
    looking.value = true
    return (known = plan(now, mine.signal).finally(() => { if (asked === mine) looking.value = false }))
  }
  async function plan(now: Row[], signal: AbortSignal): Promise<boolean> {
    try {
      const said = await weigh(level, now, signal)
      if (signal.aborted) return false
      failure.value = null
      limit.value = said.asks_above
      return true
    } catch (error) {
      if (!signal.aborted) failure.value = failureOf(error)
      return false
    }
  }

  const put = (more: (Given & Pick<Row, 'path'>)[]): void => {
    rows.value.push(...more.map((one) => {
      const title = titled(fileOf(one))
      return reactive({ ...one, ...(title === undefined ? {} : { title, own: false }), key: (keys += 1), move: false, yes: null })
    }))
    void look()
  }
  const isTheSame = (row: Row, file: File) =>
    typeof row.from !== 'string' && row.name === file.name && row.bytes === file.size && row.from.lastModified === file.lastModified
  /** Take the files of a drop or a pick, as many as fit; one that is in the form already is not
   * taken again. */
  function take(files: readonly File[]): void {
    const all = files.filter((file) => !rows.value.some((row) => isTheSame(row, file)))
    const fresh = all.slice(0, Math.max(0, AT_ONCE - rows.value.length))
    over.value = all.length - fresh.length
    if (fresh.length) put(fresh.map((file) => ({ ...givenOf(file), path: null })))
  }
  /** Take the file at a path; throws why not. */
  async function takePath(path: string): Promise<void> {
    const file = await post<Looked>(inLevel(level, 'library', 'look'), { path })
    if (rows.value.some((row) => row.from === file.path)) return
    put([{ name: file.name, title: file.name, own: true, bytes: file.bytes, from: file.path, path: file.path, sha256: file.sha256, reading: false, said: null }])
  }
  function drop(row: Row): void {
    rows.value = rows.value.filter((one) => one.key !== row.key)
    void look()
  }
  /** `title`: null for the one that its file has. */
  function entitle(row: Row, title: string | null): void {
    Object.assign(row, { title: title ?? row.name, own: title === null })
    if (row.said) row.said = { ...row.said, title_refused: null, takes_over: null, free: null } // it was of another
  }
  /** Have each file say what is typed for it by now. */
  function retitleAll(changed: readonly Row[]): void {
    for (const row of changed) entitle(row, titled(fileOf(row)) ?? null)
    if (changed.length) void look()
  }
  function retitle(row: Row, title: string, how: 'typed' | 'whole' = 'whole'): void {
    entitle(row, title)
    clearTimeout(timer)
    if (how === 'whole') void look()
    else timer = window.setTimeout(() => void look(), PAUSE)
  }

  const going = computed(() => rows.value.filter((row) => !outOf(row)))
  const wrong = (row: Row): Issue | null => (outOf(row) || isBack(row) ? null : row.said?.title_refused ?? null)
  /** What is to be put right or answered before they go: the first title that is refused, else the
   * first file that is so large that toft asks. */
  const next = (): { title: Row } | { size: Row } | null => {
    const title = going.value.find(wrong)
    if (title) return { title }
    const size = going.value.find((row) => row.said?.asks && row.yes === null)
    return size ? { size } : null
  }
  /** Wait until the server has said what adding them would do as they are now. */
  const settle = async (): Promise<boolean> => {
    let last: Promise<boolean>
    let done: boolean
    void look()
    do {
      last = known
      done = await last
    } while (last !== known)
    return done
  }
  const files = (): Coming[] => going.value.map((row) => {
    const { name, bytes, from, move, yes, own, said } = row
    const back = isBack(row)
    return { name, bytes, title: back ? said?.there?.title ?? name : row.title.trim(), own, takeOver: !!said?.takes_over, from, move, back, confirm: yes === true }
  })
  return { rows, going, limit, failure, looking, over, take, takePath, drop, retitle, retitleAll, wrong, next, settle, files }
}
export type Adding = ReturnType<typeof useAdding>

