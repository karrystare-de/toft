// The pages of the vault, for the list of screens. They are loaded with the first of them, so
// that no other page waits for them (`lazy.ts`).
import { lazily } from '../../lazy'

const pages = () => import('./pages')
export const VaultPage = lazily(async () => (await pages()).VaultPage)
export const ProfilePage = lazily(async () => (await pages()).ProfilePage)
export const VaultAcross = lazily(async () => (await pages()).VaultAcross)
