// The colours by their names (`src/colours.css`), and the page's styles with each one's value where its
// name stands: a test page finds the value of a name in no rule, and knows no `light-dark(...)`.
import names from '../src/colours.css?raw'
import styles from '../src/style.css?raw'

export type Look = 'light' | 'dark'
/** What `name` stands for in a look. One that has no dark colour yet is as it is in the light. */
export function valueIn(look: Look, name: string): string {
  const given = names.split(`\n  ${name}: `)[1]?.split(';')[0]
  if (given === undefined) throw new Error(`colours.css has no ${name}`)
  const [, light, dark] = /^light-dark\((.+), (.+)\)$/.exec(given) ?? [given, given, given]
  return (look === 'light' ? light : dark) ?? given
}
export const NAMES = [...names.matchAll(/^ {2}(--[\w-]+): /gm)].map(([, name = '']) => name)
/** The page's styles in the light look. */
export const LIGHT = styles.replace(/var\((--[\w-]+)\)/g, (all, name: string) => (NAMES.includes(name) ? valueIn('light', name) : all))
/** The names themselves as a sheet, for what asks the page for their values. */
export function giveNames(): HTMLStyleElement {
  const sheet = document.createElement('style')
  sheet.textContent = names
  document.head.append(sheet)
  return sheet
}
