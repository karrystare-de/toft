// The window's width, for what the page asks of it: `matchMedia` here goes by it. 1,024 px until a test says
// otherwise, and after it.
import { afterEach } from 'vitest'

const USUAL = 1024
const { happyDOM } = window as unknown as { happyDOM: { setViewport(size: { width: number }): void } }
export const widen = (width: number): void => happyDOM.setViewport({ width })
afterEach(() => widen(USUAL))
