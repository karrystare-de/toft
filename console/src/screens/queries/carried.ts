// A statement that another page has for the Scratch page: "Query it" of a lake's table, its rows as an
// older version had them, the rows that break a rule. It is in this page's memory alone, so it stands
// in no address and in no storage of the browser, and only until the Scratch page that it is for opens:
// that one puts it into the box once it knows what stands there.
import type { Router } from 'vue-router'
import { pageIn } from '../../levels'

/** A statement for the lakes. */
export interface Carried {
  /** With what is said of it in a comment above. */
  sql: string
  /** Whose page it comes from: `sales.orders`. */
  from: string
  /** Whether what was pressed asked for its rows, and not for the statement alone. */
  runs: boolean
}
let waiting: (Carried & { level: string }) | null = null

/** Open the Scratch page of `level` with it. */
export async function carry(router: Router, level: string, carried: Carried): Promise<void> {
  const mine = waiting = { ...carried, level }
  const { path } = router.resolve(pageIn(level, 'scratch'))
  const forget = router.afterEach((to) => { // who goes elsewhere first does not find it there later
    if (to.path === path) return
    if (waiting === mine) waiting = null
    forget()
  })
  await router.push(path)
}
/** The query whose name is typed on while it gets a new one: its page under that opens with the form for it. */
let typedOn: string | null = null
export const goOnNaming = (level: string, name: string): void => { typedOn = `${level} ${name}` }
/** Whether the page of `name`, which opens now, is that of the one. */
export function isNaming(level: string, name: string): boolean {
  const is = typedOn === `${level} ${name}`
  typedOn = null
  return is
}
/** The one for the Scratch page of `level` that opens now. */
export function carriedTo(level: string): Carried | null {
  if (waiting?.level !== level) return null
  const { sql, from, runs } = waiting
  waiting = null
  return { sql, from, runs }
}
