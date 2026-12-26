// The pages of the schedule, for the list of screens. They are loaded with the first of them, so that
// no other page waits for them (`lazy.ts`).
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const ScheduleAcross = lazily(async () => (await pages()).ScheduleAcross)
export const SchedulePage = lazily(async () => (await pages()).SchedulePage)
