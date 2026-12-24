// The parts of the design space as the rest of the page has them: loaded when one first shows.
import { late } from '../../late'

const part = (name: keyof typeof import('./designs')) => late(async () => (await import('./designs'))[name], 'the design space')
export const ChecklistPanel = part('ChecklistPanel')
export const DesignBar = part('DesignBar')
export const DesignsAcross = part('DesignsAcross')
export const DesignSections = part('DesignSections')
export const LastDesign = part('LastDesign')
export const LibraryPage = part('LibraryPage')
export const NewDesignPage = part('NewDesignPage')
