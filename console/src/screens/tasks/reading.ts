// What a line says at its end, a day, a priority and tags, read by the server while one types
// (`work.read_line`). What it read shows as chips (`ReadChips.vue`), and one press puts it back into
// the title. The line itself is never changed, so the cursor stays where it is. What the chips say is
// what is saved: a line that was read before midnight means the same after it (`read_on`).
import { computed, onBeforeUnmount, type Ref, shallowRef } from 'vue'
import type { LineRead, Read } from './tasks'

const PAUSE = 120 // ms without a letter: then it is asked what the line says

/** `text` as it is compared: the server writes a letter and its marks as one, and which space or
 * comma is between two words says nothing. A space at both ends, so that no part of a word counts. */
const asWords = (text: string) => ` ${text.normalize('NFC').toLowerCase().replace(/[\s,;.]+/g, ' ').trim()} `

/** `line`: what is typed. `keep`: the words of it that its writer put back into the title. `ask` asks
 * the server; null while there is nothing to be read. */
export function useReading<Said extends LineRead>(line: () => string, keep: Ref<string[]>, ask: (line: string, keep: string[]) => Promise<Said> | null) {
  const said: Ref<Said | null> = shallowRef(null)
  let asked: string | null = null // the line that the answer, or the one to come, is of
  let question = 0 // what an answer is to: a late one says nothing of what was typed since
  let timer: number | undefined

  function stop(): void {
    clearTimeout(timer)
    question += 1
    asked = null
  }
  /** An answer to come is of no use any more, nor is what the last one said. */
  function forget(): void {
    stop()
    said.value = null
  }
  async function again(): Promise<void> {
    stop()
    const mine = question
    const now = line().trim()
    const answer = ask(now, keep.value)
    if (!answer) return forget()
    asked = now
    try {
      const its = await answer
      if (mine === question) said.value = its
    } catch { // it is read again as it is saved, and that says what is wrong
      if (mine === question) forget()
    }
  }
  /** Something was typed. */
  function changed(): void {
    const now = line().trim()
    if (now === asked) return // a space more at its end
    forget()
    const still = keep.value.filter((words) => asWords(now).includes(asWords(words)))
    if (still.length < keep.value.length) keep.value = still // typed again, it is read again
    if (/\s/.test(now)) timer = window.setTimeout(() => void again(), PAUSE) // one word is a title
  }
  function putBack({ words }: Read): void {
    keep.value = [...keep.value, words]
    if (said.value) said.value = { ...said.value, read: said.value.read.filter((one: Read) => one.words !== words) }
    void again()
  }
  onBeforeUnmount(stop)
  return { said, read: computed((): readonly Read[] => said.value?.read ?? []), changed, again, putBack, forget }
}
