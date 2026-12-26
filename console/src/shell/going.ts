// G, then the letter of a screen, or two (the column `go` of `screens.ts`): what was typed so far.
import { ref } from 'vue'
import { hearNext } from '../keys'
import { GLOBAL, GROUPS, type Screen, SCREENS } from '../screens'

/** What G does, as the sheet of keys says it. */
export const GO_TO = 'Go to a screen'
/** The first letter of two, `''` before any; null while none is waited for. */
export const going = ref<string | null>(null)

/** Wait for the letter of a screen, and give the screen to `go`. What this gives ends it. */
export function waitForLetter(go: (screen: Screen) => void): () => void {
  const off = hearNext('goTo', (letter) => {
    const all = going.value ? `${going.value} ${letter}` : letter
    const screen = SCREENS.find((one) => one.go === all)
    if (screen) go(screen)
    else if (startingWith(all).length) going.value = all
    return screen ? 'done' : going.value === all ? 'more' : 'none'
  }, () => { going.value = null })
  going.value = ''
  return off
}

export interface Lettered extends Screen { go: string }
/** The groups of the menu, with the screens that the letters after `first` open. */
export function startingWith(first: string): { name: string; screens: Lettered[] }[] {
  const has = (screen: Screen): screen is Lettered => !!screen.go && (!first || screen.go.startsWith(`${first} `))
  return [...GROUPS, { name: 'Global', screens: [GLOBAL] }].map(({ name, screens }) => ({ name, screens: screens.filter(has) })).filter(({ screens }) => screens.length)
}
export const saidOf = (go: string): string => `G, then ${go.split(' ').join(', then ')}`
