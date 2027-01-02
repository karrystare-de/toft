// A file on its way into the library, in a request of its own: a line that says what it is, then
// its bytes, which the browser reads as they go (src/toft/console/transfers.py). Only an
// XMLHttpRequest tells how far it is.
import { Failure, heard, inLevel, lookWhen, unknownTo, unsureOf } from '../../api'
import { lost, newKey, ONCE, question, sure, Unknown } from '../../recognise'
import type { Told } from '../../undos'
import type { Added } from './shapes'

const SENT = 'application/vnd.toft.file'
const READ_WHOLE = 256 * 1024 * 1024 // a file no larger is read to see whether it is here already

/** What is said of a file as it comes: `file` is the id of the one that is missing it. */
export interface Said { name: string; title?: string; source?: string; tags?: string[]; confirm?: boolean; file?: string; text?: string; about?: string; draft?: object }
export interface Sending<Answer = Added> { answer: Promise<Answer & Told>; stop: () => void }

/** Its reader stopped it before all of it had gone: nothing of it is kept, and nothing went wrong. */
export class Stopped extends Error {}

/** Send `file`; `told` hears how many bytes of it have gone. `at`: what takes it, in the level. */
export function sendFile<Answer = Added>(level: string, file: Blob, said: Said, told: (gone: number) => void = () => undefined, at = ['library', 'send']): Sending<Answer> {
  const request = new XMLHttpRequest()
  const head = new Blob([JSON.stringify(said), '\n'])
  const to = inLevel(level, ...at)
  let isStopped = false
  let key: string | undefined
  let tries = 0
  let isWhole = false // whether one of them sent all of it: then the console may have it, whatever came after
  const stopped = () => (isWhole ? new Failure(STOPPED_LATE) : new Stopped())
  const answer = new Promise<Answer & Told>((done, failed) => {
    const go = () => {
      if (isStopped) return failed(stopped())
      tries += 1
      key ??= newKey()
      const { headers, check } = question()
      request.onload = () => {
        void Promise.resolve(check?.((name) => request.getResponseHeader(name))).then(() => {
          const said = readOf(request.responseText)
          done(heard<Answer & Told>(to, said !== null && request.status === 200, said, key))
        }).catch((error: unknown) => failed(unsureOf(error)))
      }
      request.open('POST', to)
      request.setRequestHeader('Content-Type', SENT)
      for (const [name, value] of Object.entries({ ...headers, ...(key && { [ONCE]: key }) })) request.setRequestHeader(name, value)
      request.send(new Blob([head, file]))
    }
    request.upload.onprogress = ({ loaded }) => told(Math.min(file.size, Math.max(0, loaded - head.size)))
    request.upload.onload = () => { isWhole = true }
    request.onerror = () => { again().catch((error: unknown) => failed(isStopped ? stopped() : unsureOf(error))) }
    request.onabort = () => failed(stopped())
    /** It got no answer, and the browser does not say why: the file could not be read to its end, or
     * the answer alone was lost. The console says that again to the same key. */
    const again = async () => {
      lost()
      await sure(true)
      if (!await isReadable(file)) throw new Failure(isWhole ? NOT_READ_AGAIN : NOT_READ)
      if (!key || tries > 1) throw new Unknown(false)
      go()
    }
    const first = sure(true)
    if (first) first.then(go, (error: unknown) => failed(unknownTo(error)))
    else go()
  })
  lookWhen(answer)
  return { answer, stop: () => { isStopped = true; request.abort() } }
}

function readOf(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

const NOT_READ = {
  code: 'FILE_NOT_SENT',
  message: 'the browser could not read the file to its end, so nothing of it was kept',
  hint: 'It was changed, moved or closed off meanwhile: give it again. A folder can’t be given, only the files in it.',
}
const NOT_READ_AGAIN = {
  code: 'FILE_NOT_SENT',
  message: 'the connection broke before the console said what came of this, and the file can’t be read any more to ask again',
  hint: 'It may be there or not: look for it before you give it again.',
  unsure: true,
}
const STOPPED_LATE = {
  code: 'FILE_STOPPED',
  message: 'it was stopped once all of it had gone, so it may be there or not',
  hint: 'Look for it before you give it again.',
  unsure: true,
}
/** Whether the browser can read it still: it gives nothing of one that was changed since. */
const isReadable = (file: Blob): Promise<boolean> => file.slice(-1).arrayBuffer().then(() => true, () => false)

/** What a file is known by, or null for one that is too large to be read just to ask: the server
 * finds out as it comes. */
export async function digestOf(file: Blob): Promise<string | null> {
  if (file.size > READ_WHOLE) return null
  const bytes = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return [...new Uint8Array(bytes)].map((byte) => byte.toString(16).padStart(2, '0')).join('')
}
