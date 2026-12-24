// The pages of the pipelines, for the list of screens. They are loaded with the first of them, so
// that no other page waits for them (`lazy.ts`).
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const PipelinesPage = lazily(async () => (await pages()).PipelinesPage)
export const PipelinePage = lazily(async () => (await pages()).PipelinePage)
export const PipelinesAcross = lazily(async () => (await pages()).PipelinesAcross)
