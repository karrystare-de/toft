// The colours by their names (`src/colours.css`), and the page's styles with each one's value where its
// name stands: a test page finds the value of a name in no rule, and knows no `light-dark(...)`.
import { vi } from 'vitest'
import names from '../src/colours.css?raw'
import styles from '../src/style.css?raw'

export type Look = 'light' | 'dark'
export const LOOKS: readonly Look[] = ['light', 'dark']
/** What `name` stands for in each look: in both the same when it has one value (`ALIKE` of contrast.test.ts). */
export function valuesOf(name: string): Record<Look, string> {
  const given = names.split(`\n  ${name}: `)[1]?.split(';')[0]
  if (given === undefined) throw new Error(`colours.css has no ${name}`)
  const [, light = given, dark = given] = /^light-dark\((.+), (.+)\)$/.exec(given) ?? []
  return { light, dark }
}
export const valueIn = (look: Look, name: string): string => valuesOf(name)[look]
export const NAMES = [...names.matchAll(/^ {2}(--[\w-]+): /gm)].map(([, name = '']) => name)
/** The page's styles in a look. */
export const stylesIn = (look: Look): string => styles.replace(/var\((--[\w-]+)\)/g, (all, name: string) => (NAMES.includes(name) ? valueIn(look, name) : all))
export const LIGHT = stylesIn('light')
/** The names themselves as a sheet, for what asks the page for their values. */
export function giveNames(): HTMLStyleElement {
  const sheet = document.createElement('style')
  sheet.textContent = names
  document.head.append(sheet)
  return sheet
}
/** What a browser makes of a colour's name, which a test page does not: the value for the look that the
 * element has, by its `color-scheme`. `isForced`: the system puts its own colours in place of a page's, but
 * for what keeps its own (Windows' contrast themes). */
export function takeLooks({ isForced = false } = {}): void {
  const real = window.getComputedStyle.bind(window)
  vi.spyOn(window, 'getComputedStyle').mockImplementation((element) => {
    const { style } = element as HTMLElement
    const [, name] = /^var\((--[\w-]+)\)$/.exec(style.color) ?? []
    if (!name || !NAMES.includes(name)) return real(element)
    const color = isForced && style.getPropertyValue('forced-color-adjust') !== 'none' ? 'rgb(255, 255, 255)' : valueIn(style.colorScheme === 'dark' ? 'dark' : 'light', name)
    return Object.create(real(element), { color: { value: color } }) as CSSStyleDeclaration
  })
}
