// The document that was just made: its page opens with the cursor in its text. It is kept in the
// page's memory for that one time.
let made: string | null = null
export const madeNow = (id: string): void => { made = id }
export function wasMadeNow(id: string): boolean {
  const is = made === id
  if (is) made = null
  return is
}
