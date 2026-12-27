// A file on its way into the library, in a request of its own: a line that says what it is, then
// its bytes, which the browser reads as they go (src/toft/console/transfers.py). Only an
// XMLHttpRequest tells how far it is.
import { Failure, get, heard, inLevel, unknownTo } from '../../api'
import { PROOF, question, sure } from '../../recognise'
import type { Told } from '../../undos'
import type { Added } from './shapes'

const SENT = 'application/vnd.toft.file'
const READ_WHOLE = 256 * 1024 * 1024 // a file no larger is read to see whether it is here already

/** What is said of a file as it comes: `file` is the id of the one that is missing it. */
export interface Said { name: string; title?: string; source?: string; tags?: string[]; confirm?: boolean; file?: string; text?: string; about?: string; draft?: object }
export interface Sending<Answer = Added> { answer: Promise<Answer & Told>; stop: () => void }

/** Its reader stopped it: nothing of it is kept, and nothing went wrong. */
export class Stopped extends Error {}

/** Send `file`; `told` hears how many bytes of it have gone. `at`: what takes it, in the level. */
export function sendFile<Answer = Added>(level: string, file: Blob, said: Said, told: (gone: number) => void = () => undefined, at = ['library', 'send']): Sending<Answer> {
  const request = new XMLHttpRequest()
  const head = new Blob([JSON.stringify(said), '\n'])
  let isStopped = false
  const answer = new Promise<Answer & Told>((done, failed) => {
    const go = () => {
      if (isStopped) return failed(new Stopped())
      const { headers, check } = question()
      request.onload = () => {
        void Promise.resolve(check?.(request.getResponseHeader(PROOF))).then(() => {
          const said = readOf(request.responseText)
          done(heard<Answer & Told>(said !== null && request.status === 200, said))
        }).catch((error: unknown) => failed(unknownTo(error)))
      }
      request.open('POST', inLevel(level, ...at))
      request.setRequestHeader('Content-Type', SENT)
      for (const [name, value] of Object.entries(headers)) request.setRequestHeader(name, value)
      request.send(new Blob([head, file]))
    }
    request.upload.onprogress = ({ loaded }) => told(Math.min(file.size, Math.max(0, loaded - head.size)))
    request.onerror = () => { void whyNot().then(failed) }
    request.onabort = () => failed(new Stopped())
    const first = sure(true)
    if (first) first.then(go, (error: unknown) => failed(unknownTo(error)))
    else go()
  })
  return { answer, stop: () => { isStopped = true; request.abort() } }
}

function readOf(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

/** The browser does not say why a request did not go: the console is gone, or the file is. */
async function whyNot(): Promise<Failure> {
  try {
    await get('/api/start')
  } catch (error) {
    return error as Failure
  }
  return new Failure({
    code: 'FILE_NOT_SENT',
    message: 'the browser could not read the file to its end, so nothing of it was kept',
    hint: 'It was changed, moved or closed off meanwhile: give it again. A folder can’t be given, only the files in it.',
  })
}

/** What a file is known by, or null for one that is too large to be read just to ask: the server
 * finds out as it comes. */
export async function digestOf(file: Blob): Promise<string | null> {
  if (file.size > READ_WHOLE) return null
  const bytes = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return [...new Uint8Array(bytes)].map((byte) => byte.toString(16).padStart(2, '0')).join('')
}
