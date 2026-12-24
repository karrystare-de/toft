// The pages of the runtimes, for the list of screens. They are loaded with the first of them, so
// that no other page waits for them (`lazy.ts`).
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const RuntimesPage = lazily(async () => (await pages()).RuntimesPage)
export const RuntimePage = lazily(async () => (await pages()).RuntimePage)
export const RuntimesAcross = lazily(async () => (await pages()).RuntimesAcross)
