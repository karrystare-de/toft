// The weekly review's pages, for the table of screens: none is loaded before it shows.
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const ReviewPage = lazily(async () => (await pages()).ReviewPage)
export const ReviewAcross = lazily(async () => (await pages()).ReviewAcross)
