// A line that is typed in a page and not sent yet, or was refused: who leaves the page, by whatever way,
// finds it there again. It is in the memory of the page that is open, as what was typed in a run form is
// (`screens/search/left.ts`), and never in the browser's storage.
//
// It is no draft on the server (`drafts.ts`): that is one text of one thing until it is saved, and here
// the field is free at once for the next line, while the one before is still being added.
import { onBeforeUnmount, ref, type Ref } from 'vue'
import { useRoute } from 'vue-router'

export interface Unsent {
  /** What is typed in the field; '' for nothing. */
  text: Ref<string>
  /** `line` was sent and refused: it is before what is typed now, or there for who comes back. */
  refused: (line: string) => void
  /** `line` was sent and taken: it is not there again, wherever it was kept meanwhile. */
  taken: (line: string) => void
}
interface Field { text: Ref<string>; put: (text: string) => void }

/** What was typed in a field that is not open now. More than one line when its page was open on both
 * sides, or left twice: none takes the place of another. */
const kept = new Map<string, string[]>()
const open = new Map<string, Field[]>() // the newest last
const inOne = (...lines: string[]) => lines.filter((line) => line.trim()).join(' ')

/** The field `name` of this page, with what was typed in it when the page was left. `came`: a line that
 * was refused was put into it. */
export function useUnsent(name: string, came: () => void = () => undefined): Unsent {
  const key = `${useRoute().path} ${name}`
  const text = ref(inOne(...kept.get(key) ?? []))
  kept.delete(key) // it is in one place at a time: here, until this one is left
  const mine: Field = { text, put: (line) => { text.value = line; came() } }
  open.set(key, [...open.get(key) ?? [], mine])
  onBeforeUnmount(() => {
    open.set(key, (open.get(key) ?? []).filter((one) => one !== mine))
    if (text.value.trim()) keep(text.value)
  })
  const keep = (line: string) => kept.set(key, [...kept.get(key) ?? [], line])
  /** Where it was sent from, or else the one that was opened since. */
  const its = () => (open.get(key)?.includes(mine) ? mine : open.get(key)?.at(-1))
  return {
    text,
    refused(line) {
      const field = its()
      if (field) field.put(inOne(line, field.text.value))
      else keep(line)
    },
    taken(line) {
      kept.set(key, (kept.get(key) ?? []).filter((one) => one.trim() !== line))
      const field = its()
      if (field?.text.value.trim() === line) field.put('')
    },
  }
}
export function forgetUnsent(): void {
  kept.clear()
  open.clear()
}
