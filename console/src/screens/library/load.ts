// The pages of the library, for the list of screens. They are loaded with the first of them, so that
// no other page waits for them (`lazy.ts`).
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const LibraryPage = lazily(async () => (await pages()).LibraryPage)
export const FilePage = lazily(async () => (await pages()).FilePage)
export const LibraryAcross = lazily(async () => (await pages()).LibraryAcross)
