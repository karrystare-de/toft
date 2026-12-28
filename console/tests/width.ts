// The window's width, for what the page asks of it: `matchMedia` here goes by it. 1,024 px until a test says
// otherwise, and after it. A page's own width is none here, as nothing is laid out, until one is given.
import { afterEach, vi } from 'vitest'

const USUAL = 1024
const { happyDOM } = window as unknown as { happyDOM: { setViewport(size: { width: number }): void } }
export const widen = (width: number): void => happyDOM.setViewport({ width })

let given: { mockRestore(): void } | null = null
/** Each page that opens now has so much room. */
export function giveRoom(width: number): void {
  given?.mockRestore()
  given = vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function (this: Element) { return this.matches('main, .beside-page') ? width : 0 })
}
afterEach(() => {
  widen(USUAL)
  given?.mockRestore()
  given = null
})
