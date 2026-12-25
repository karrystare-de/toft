// The pages of the projects, for the list of screens. They are loaded with the first of them, so
// that no other page waits for them (`lazy.ts`).
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const ProjectsPage = lazily(async () => (await pages()).ProjectsPage)
export const ProjectPage = lazily(async () => (await pages()).ProjectPage)
export const ProjectsAcross = lazily(async () => (await pages()).ProjectsAcross)
