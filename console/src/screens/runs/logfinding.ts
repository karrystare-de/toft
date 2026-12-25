// What the find field of a run's log looks for, and the line that its reader is at. The server looks,
// over the whole log and as a reader is shown it, half a second at a time: so a page can stop it, and a
// log of any size is never here. The words are sent in no address and kept nowhere.
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { failureOf, type Issue, post } from '../../api'
import { wordsOf } from '../../gridfind'

/** A line that has the words: where it is, in bytes, and which one it is. */
export interface Found { at: number; end: number; line: number; lines: number }
interface Answer {
  live: boolean
  size: number
  /** Where what is still held of a long one begins. */
  first?: number
  found: Found | null
  reached: number
  done: boolean
}
interface With {
  address: () => string
  /** Load what is around it and scroll there. */
  show: (found: Found, signal: AbortSignal) => Promise<void>
}
const WAIT = 200 // ms after a letter: the next one may be on its way
const SLOW = 400 // ms after which a look says how far it is
const END = Number.MAX_SAFE_INTEGER // the server takes the log's own
const number = (n: number) => n.toLocaleString('en')

export function useLogFind({ address, show }: With) {
  /** What is looked for; null while nothing is. */
  const wanted = ref<string | null>(null)
  const words = computed(() => wordsOf(wanted.value ?? ''))
  const hit = shallowRef<Found | null>(null)
  const failed = shallowRef<Issue | null>(null)
  const told = ref('') // how the last look went
  const slowly = ref<string | null>(null) // how far this one is, once it takes long
  let asked: { by: 1 | -1; signal: AbortSignal; stop: () => void } | undefined
  let typed: number | undefined

  async function look(by: 1 | -1, from: number | null): Promise<void> {
    halt()
    const mine = new AbortController()
    const { signal } = mine
    asked = { by, signal, stop: () => mine.abort() }
    failed.value = null
    const text = wanted.value ?? ''
    const began = Date.now()
    let [at, round] = [from, false]
    try {
      for (;;) {
        const said = await post<Answer>(address(), by === 1 ? { text, after: at ?? 0 } : { text, before: at ?? END }, { signal })
        signal.throwIfAborted()
        if (said.found) {
          await show(said.found, signal)
          signal.throwIfAborted()
          told.value = sayFound(said, said.found, by, round)
          hit.value = said.found
          return
        }
        const past = from !== null && round && (by === 1 ? said.reached >= from : said.reached <= from)
        if (past || (said.done && (from === null || round))) {
          told.value = sayNone(said)
          hit.value = null
          return
        }
        at = said.done ? null : said.reached // after the last line comes the first
        round ||= said.done
        if (Date.now() - began >= SLOW) slowly.value = sayFar(said, by)
      }
    } catch (error) {
      if (signal.aborted) return
      failed.value = failureOf(error)
      told.value = ''
      hit.value = null
    } finally {
      if (asked?.signal === signal) halt()
    }
  }
  const them = () => (words.value.length === 1 ? 'it' : 'them')
  const kept = ({ live, first }: Answer) => (first ? ' that are still held' : live ? ' so far' : '')
  function sayFound(said: Answer, { at, line, lines }: Found, by: 1 | -1, round: boolean): string {
    const [was, place] = [hit.value, `Line ${number(line)} of ${number(lines)}${kept(said)}`]
    if (round && was?.at === at) return `${place}: no other line has ${them()}.`
    if (round) return `${place}, from the ${by === 1 ? 'top' : 'end'} again.`
    return `${place}${was?.line === line && was.at !== at ? `, further ${by === 1 ? 'on' : 'back'} in it` : ''}.`
  }
  const sayNone = (said: Answer): string => `No line${kept(said)} has ${words.value.length === 1 ? 'that' : 'all of these words'}.`
  function sayFar({ reached, size }: Answer, by: 1 | -1): string {
    const share = size ? (by === 1 ? reached : size - reached) / size : 0
    return `Looked through ${Math.floor(share * 100)}% of the log. Esc stops it.`
  }

  function halt(): void {
    window.clearTimeout(typed)
    typed = undefined
    asked?.stop()
    asked = undefined
    slowly.value = null
  }
  /** To the next line that has the words, or the one before; after the last comes the first. */
  function step(by: 1 | -1): void {
    if (!words.value.length || asked?.by === by) return // it is on its way
    const now = hit.value
    if (now && typed === undefined) void look(by, by === 1 ? now.end : now.at)
    else void look(by, now?.at ?? null)
  }
  function begin(): void { wanted.value = '' }
  function stop(): void {
    halt()
    wanted.value = hit.value = failed.value = null
    told.value = ''
  }
  /** The log is another text now, as when a job ends: the line is looked for in that. */
  function again(): void {
    if (hit.value) void look(1, hit.value.at)
  }
  watch(wanted, (now) => {
    halt()
    if (now === null) return
    if (words.value.length) typed = window.setTimeout(() => void look(1, hit.value?.at ?? null), WAIT)
    else { hit.value = failed.value = null; told.value = '' }
  }, { flush: 'sync' })
  onBeforeUnmount(halt)
  return { wanted, words, hit, failed, said: computed(() => slowly.value ?? told.value), step, begin, stop, again }
}
