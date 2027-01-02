// All that was opened lately, for the table of screens: it is loaded as it first shows.
import { lazily } from '../../lazy'

export const RecentPage = lazily(async () => (await import('./pages')).RecentPage)
