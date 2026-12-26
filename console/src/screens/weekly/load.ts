// The weekly review's pages, for the table of screens: none is loaded before it shows.
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const WeeklyPage = lazily(async () => (await pages()).WeeklyPage)
export const WeeklyAcross = lazily(async () => (await pages()).WeeklyAcross)
