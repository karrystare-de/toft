// A new initiative opens on its page with the cursor where its first task is typed. That is kept
// in the page's memory, for that one time.
import { toText } from '../../letters'

let made: string | null = null
export function madeNow(id: string): void {
  made = id
  toText()
}
export function wasMadeNow(id: string): boolean {
  const is = made === id
  if (is) made = null
  return is
}
