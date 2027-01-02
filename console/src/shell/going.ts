// G, then the letter of a screen, or two (the column `go` of `screens.ts`), or the number of a pin: what was typed
// so far.
import { ref } from 'vue'
import { hearNext } from '../keys'
import { AT_GLOBAL, GLOBAL, GROUPS, type Screen, SCREENS } from '../screens'

/** What G does, as the sheet of keys says it. */
export const GO_TO = 'Go to a screen'
/** The first letter of two, `''` before any; null while none is waited for. */
export const going = ref<string | null>(null)

/** Wait for the letter of a screen, and give the screen to `go`, or for the number of a pin, from 1, and give that to
 * `toPin`, which a level has. What this gives ends it. */
export function waitForLetter(go: (screen: Screen) => void, toPin: ((place: number) => void) | null): () => void {
  const off = hearNext('goTo', (letter) => {
    if (toPin && !going.value && /^[1-9]$/.test(letter)) {
      toPin(Number(letter))
      return 'done'
    }
    const all = going.value ? `${going.value} ${letter}` : letter
    const screen = SCREENS.find((one) => one.go === all)
    if (screen) go(screen)
    else if (SCREENS.some((one) => one.go?.startsWith(`${all} `))) going.value = all
    return screen ? 'done' : going.value === all ? 'more' : 'none'
  }, () => { going.value = null })
  going.value = ''
  return off
}

export interface Lettered extends Screen { go: string }
/** The groups of the menu, with the screens that the letters after `first` open. Global's own pages are first at
 * Global (`level` null), by the names that they have there; in a level the way to it is last. */
export function startingWith(first: string, level: string | null): { name: string; screens: Lettered[] }[] {
  const has = (screen: Screen): screen is Lettered => !!screen.go && (!first || screen.go.startsWith(`${first} `))
  const own = level === null ? AT_GLOBAL.map(({ screen, label }) => ({ ...screen, label })) : [GLOBAL]
  const others = GROUPS.map(({ name, screens }) => ({ name, screens: screens.filter(({ path }) => !own.some((one) => one.path === path)) }))
  const all = { name: 'All levels', screens: own }
  return (level === null ? [all, ...others] : [...others, all]).map(({ name, screens }) => ({ name, screens: screens.filter(has) })).filter(({ screens }) => screens.length)
}
export const saidOf = (go: string): string => `G, then ${go.split(' ').join(', then ')}`
