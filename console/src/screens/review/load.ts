// The Review queue, as the rest of the page has it: loaded when it is first opened (`lazy.ts`).
import { lazily } from '../../lazy'

type Pages = typeof import('./pages')
const page = (name: keyof Pages) => lazily(async () => (await import('./pages'))[name])
export const ReviewAcross = page('ReviewAcross')
export const ReviewPage = page('ReviewPage')
