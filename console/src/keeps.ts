// What each screen keeps of how it is left ("What the screen review settled"): this table alone says
// it. A page with filters that is not here fails a test (`tests/keeps.test.ts`), and so does one of its
// filters that is in none of the four lists.
import { labelOf } from './levels'
import type { Choice } from './components/ChoiceRow.vue'
import { openedBy, STARTED } from './screens/runs/filters'
import { statusLabel } from './status'
import { inWords, visible } from './text'

/** What a value is called where its page calls it another thing: by its value, or in `level`; `named`:
 * it is an id, and the server knows the name of its thing. */
type Says = Record<string, string> | ((value: string, level: string) => string) | 'named'
export interface Keeps {
  /** Kept, and each takes rows away: the page says so as it opens with one ("Opened as you left it"),
   * by the name that is given here, and "Clear filters" takes it back. */
  hides: Record<string, string | readonly [name: string, says: Says]>
  /** Kept, and takes nothing away: an order, a view, or what shows more. "Clear filters" leaves it. */
  looks?: readonly string[]
  /** Not kept, as only a link or a saved view sets it: "Clear filters" takes it back. */
  links?: readonly string[]
  /** Not kept and no filter: where in the screen its reader is. */
  places?: readonly string[]
}

const choices = (all: readonly Choice[]): Says => Object.fromEntries(all.map(({ value, label }) => [value, label]))
const none = (value: string): string => (value === '-' ? 'none' : visible(value))

/** By the address of the page after its level. */
export const KEEPS: Record<string, Keeps> = {
  runs: {
    hides: {
      started: ['Started', choices(STARTED)], status: ['Status', statusLabel], runtime: 'Runs in', module: ['Module', none],
      in_environment: ['Environment', none], opened_by: ['Started from', openedBy],
    },
    looks: ['children'],
    links: ['artifact'],
  },
}

/** The page at `path`, when it keeps how it is left. */
export function keepsAt(path: string): { level: string; screen: string; keeps: Keeps } | null {
  const [, named = '', screen = ''] = /^\/l\/([^/]+)\/(.+)$/.exec(path) ?? []
  const keeps = Object.hasOwn(KEEPS, screen) ? KEEPS[screen] : undefined
  return keeps ? { level: decodeURIComponent(named), screen, keeps } : null
}

/** A filter as the line at the top of its page says it: `Status` and `failed`. `nameOf` an id. */
export function saidOf({ hides }: Keeps, filter: string, value: string, level: string, nameOf: (id: string) => string): { name: string; value: string } {
  const [name, says] = [hides[filter] ?? filter].flat() as [string, Says?]
  const one = (each: string) =>
    (says === 'named' ? visible(nameOf(each)) : typeof says === 'function' ? says(each, level) : says?.[each] ?? inWords(each))
  return { name, value: value.split(',').filter(Boolean).map(one).join(', ') }
}
/** The value of the filter `level`, of a level that its reader calls by its name. */
export const ofLevel = (value: string, level: string): string => (value === 'personal' ? 'Personal' : labelOf(level))
