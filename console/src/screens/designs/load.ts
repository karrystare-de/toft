// The design space as the rest of the page has it: loaded when a part of it first shows, so that no
// other page waits for it (`lazy.ts`).
import { lazily } from '../../lazy'

type Pages = typeof import('./pages')
const page = (name: keyof Pages) => lazily(async () => (await import('./pages'))[name])
export const DesignsAcross = page('DesignsAcross')
export const LastDesign = page('LastDesign')
export const LibraryPage = page('LibraryPage')
export const NewDesignPage = page('NewDesignPage')
// a design's page is a document's, with these in it
const part = (name: keyof Pages) => lazily(async () => (await import('./pages'))[name], 'the design space')
export const ChecklistPanel = part('ChecklistPanel')
export const DesignBar = part('DesignBar')
export const DesignSections = part('DesignSections')
export const ProjectButton = part('ProjectButton')
