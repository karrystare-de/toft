// Initiatives, for the rest of the console: none of it is loaded before it shows.
import { lazily } from '../../lazily'

const pages = () => import('./pages')
export const InitiativesPage = lazily(pages, 'InitiativesPage')
export const InitiativePage = lazily(pages, 'InitiativePage')
export const InitiativesAcross = lazily(pages, 'InitiativesAcross')
/** Which initiatives a thing belongs to, for its own page. */
export const InitiativeField = lazily(pages, 'InitiativeField')
