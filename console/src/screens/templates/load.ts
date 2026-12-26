// The Templates screen, as the rest of the page has it: loaded when it is first opened (`lazy.ts`).
import { lazily } from '../../lazy'

type Pages = typeof import('./pages')
const page = (name: keyof Pages) => lazily(async () => (await import('./pages'))[name])
export const TemplatePage = page('TemplatePage')
export const TemplatesAcross = page('TemplatesAcross')
export const TemplatesPage = page('TemplatesPage')
