// What adding files would do, as the server says of each before any is sent (`library/plan`).
import { inLevel, post } from '../../api'
import { digestOf } from './sending'
import type { Offered, Plan, Planned } from './shapes'

/** Files that are asked about at once, as many as the server takes. */
export const AT_ONCE = 200

/** A file to be added: one the browser has, or one at a path of this computer. */
export interface Given {
  name: string
  bytes: number
  from: File | string
  title: string
  /** Whether that is its own title, of its name: it is numbered then, as it is added, when another
   * file has it by that time. */
  own: boolean
  /** What it is known by; '' for one that is not read here: the server finds out as it comes. */
  sha256: string | null
  /** Whether it is being read, to see whether it is here already. */
  reading: boolean
  /** What adding it would do; null until the server said. */
  said: Planned | null
}
export const givenOf = (file: File, name = file.name): Given =>
  ({ name, bytes: file.size, from: file, title: name, own: true, sha256: null, reading: false, said: null })

/** Ask what adding `files` would do, and write it in each. One that is as large as a file that is
 * here is read to its end, and asked about again: it may be the same. Nothing is written once
 * `signal` says that it is of no use. */
export async function weigh(level: string, files: Given[], signal: AbortSignal): Promise<Plan> {
  const ask = async (): Promise<Plan> => {
    const offered: Offered[] = files.map(({ name, bytes, sha256, title, own }) => ({ name, bytes, sha256: sha256 || null, ...(!own && { title }) }))
    const plan = await post<Plan>(inLevel(level, 'library', 'plan'), { files: offered }, { signal })
    if (!signal.aborted) {
      files.forEach((file, at) => {
        file.said = plan.files[at] ?? null
        if (file.own) file.title = file.said?.title ?? file.title // as a title can be
      })
    }
    return plan
  }
  const plan = await ask()
  const unread = files.filter(({ said, sha256, from }) => said?.same_size && !said.there && sha256 === null && typeof from !== 'string')
  for (const file of unread) {
    if (signal.aborted) return plan
    await read(file) // one at a time: it is in the page's memory meanwhile
  }
  return !signal.aborted && unread.some(({ sha256 }) => sha256) ? ask() : plan
}
/** Read a file to its end, for what it is known by. One that can't be read says so when it is
 * sent. */
async function read(file: Given): Promise<void> {
  file.reading = true
  try {
    file.sha256 = (await digestOf(file.from as File)) ?? ''
  } catch {
    file.sha256 = ''
  } finally {
    file.reading = false
  }
}
