// The parts that what a text shows is made of (`embedded.ts`, `preset.ts`): elements, as the editor
// draws them in its own tree, where no component of the console reaches.
import { when, wholeMoment } from '../../time'

/** Opens an address of the console. */
export type Open = (to: string) => void

export function part(tag: string, ...inside: (Node | string)[]): HTMLElement {
  const element = document.createElement(tag)
  element.append(...inside)
  return element
}
/** A moment as `TimeOf` shows it. */
export const moment = (at: string): HTMLElement => Object.assign(part('time', when(at)), { title: wholeMoment(at) })
/** One line in place of what is not there to show. */
export function line(...inside: (Node | string)[]): HTMLElement {
  const element = part('span', ...inside)
  element.className = 'cm-shows-line'
  return element
}
/** A link that a click opens in the console. The keyboard's way is Ctrl+Enter in the `![[link]]`:
 * in the middle of a text Tab would stop at each. */
export function link(to: string, open: Open, look: string, ...inside: (Node | string)[]): HTMLElement {
  const element = part('a', ...inside) as HTMLAnchorElement
  Object.assign(element, { href: to, className: look, tabIndex: -1 })
  element.addEventListener('click', (event) => {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    open(to)
  })
  return element
}
