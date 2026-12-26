// The Scratch page, for the rest of the console: none of it is loaded before it shows.
import { lazily } from '../../lazy'

export const ScratchPage = lazily(async () => (await import('./pages')).ScratchPage)
