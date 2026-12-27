// The Inbox's pages, for the table of screens: none is loaded before it shows.
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const InboxPage = lazily(async () => (await pages()).InboxPage)
export const InboxAcross = lazily(async () => (await pages()).InboxAcross)
export const CapturePage = lazily(async () => (await pages()).CapturePage)
