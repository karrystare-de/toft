// The pages of the notebooks, for the list of screens, and JupyterLab's frames, for the shell. They
// are loaded with the first of them, so that no other page waits for them (`lazy.ts`).
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const NotebooksPage = lazily(async () => (await pages()).NotebooksPage)
export const NotebooksAcross = lazily(async () => (await pages()).NotebooksAcross)
export const LabFrames = lazily(async () => (await pages()).LabFrames, 'JupyterLab')
