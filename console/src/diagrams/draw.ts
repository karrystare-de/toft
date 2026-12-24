// Has a diagram's text drawn by the worker, which is started with the first one and ended when
// nothing was drawn for a while. One is drawn at a time; one that takes too long is given up, and
// the worker with it, as nothing else stops it.
import type { Drawn, Fault } from './render'

export type { Drawn, Fault, Picture } from './render'

const PATIENCE = 4000 // ms for one diagram
const START = 10_000 // ms for the worker to be there, with all of Mermaid
const IDLE = 60_000 // ms without one, after which the worker goes
const KEPT = 60 // drawn ones, so that a text is not drawn again for each letter beside it

const TOO_LONG: Fault = { passing: true, fault: `It took over ${PATIENCE / 1000} seconds to draw. It is tried again when you type or reload the page; if it stays so, split it into several. Its text is kept.` }
const NOT_LOADED: Fault = { passing: true, fault: 'What draws diagrams could not be loaded. Reload the page; if the console was stopped, start it again with toft console.' }

interface Job { text: string; signal: AbortSignal; done: (drawn: Drawn) => void }
type Said = { ready: true } | { ready?: undefined; id: number; drawn: Drawn }

const drawn = new Map<string, Drawn>()
let waiting: Job[] = []
let now: { id: number; job: Job } | null = null
let worker: Worker | null = null
let ready = false
let timer: number | undefined
let ids = 0

/** What became of this text, if it was drawn before. */
export const drawnBefore = (text: string): Drawn | undefined => drawn.get(text)

/** Draw it, after those that were asked for before. It gives no answer once `signal` says that
 * nobody waits for it. */
export function draw(text: string, signal: AbortSignal): Promise<Drawn> {
  return new Promise((done) => {
    waiting.push({ text, signal, done })
    next()
  })
}

function next(): void {
  if (now) return
  waiting = waiting.filter(({ signal }) => !signal.aborted)
  const job = waiting.shift()
  clearTimeout(timer)
  if (!job) {
    timer = window.setTimeout(end, IDLE)
    return
  }
  now = { id: (ids += 1), job }
  const before = drawn.get(job.text)
  if (before) finish(before)
  else if (worker) ask()
  else start()
}

function ask(): void {
  if (!now || !ready) return // it is asked once the worker is there
  clearTimeout(timer)
  timer = window.setTimeout(() => { end(); finish(TOO_LONG) }, PATIENCE)
  worker?.postMessage({ id: now.id, text: now.job.text })
}

function start(): void {
  try {
    worker = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' })
  } catch {
    notLoaded()
    return
  }
  timer = window.setTimeout(notLoaded, START)
  worker.onmessage = ({ data }: MessageEvent<Said>) => {
    if (data.ready) {
      ready = true
      ask()
    } else if (data.id === now?.id) finish(data.drawn)
  }
  worker.onerror = (event) => { // it was not there, or Mermaid broke it
    event.preventDefault()
    if (!ready) return notLoaded()
    end()
    finish({ fault: 'Mermaid could not draw it. Its text is kept.' })
  }
}

/** The worker did not come: that is so for each that waits, and none waits as long again. */
function notLoaded(): void {
  end()
  const others = waiting
  waiting = []
  for (const { signal, done } of others) if (!signal.aborted) done(NOT_LOADED)
  finish(NOT_LOADED)
}

function finish(answer: Drawn): void {
  if (!now) return
  clearTimeout(timer)
  const { job } = now
  now = null
  if (!('fault' in answer && answer.passing)) {
    drawn.delete(job.text)
    drawn.set(job.text, answer)
    for (const first of [...drawn.keys()].slice(0, -KEPT)) drawn.delete(first)
  }
  if (!job.signal.aborted) job.done(answer)
  next()
}

function end(): void {
  clearTimeout(timer)
  worker?.terminate()
  worker = null
  ready = false
}
