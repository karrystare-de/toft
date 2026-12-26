// The page of Global, for the list of screens. It is loaded when it is opened (`lazy.ts`): no other
// page waits for it.
import { lazily } from '../../lazy'

export const EveryLevelPage = lazily(async () => (await import('./pages')).EveryLevelPage)
