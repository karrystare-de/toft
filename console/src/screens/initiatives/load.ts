// Initiatives, for the rest of the console: none of it is loaded before it shows.
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const InitiativesPage = lazily(async () => (await pages()).InitiativesPage)
export const InitiativePage = lazily(async () => (await pages()).InitiativePage)
export const InitiativesAcross = lazily(async () => (await pages()).InitiativesAcross)
/** Which initiatives a thing belongs to, for its own page. */
export const InitiativeField = lazily(async () => (await pages()).InitiativeField, 'its initiatives')
