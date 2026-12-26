// Today's pages, for the table of screens: none is loaded before it shows.
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const TodayPage = lazily(async () => (await pages()).TodayPage)
export const TodayAcross = lazily(async () => (await pages()).TodayAcross)
