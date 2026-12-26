import type { Place } from '../../drafts'

/** Where an artifact's description is typed; null for one of personal's in a tenant, which is typed on
 * in Personal alone. */
export const describing = (level: string, id: string, name = 'this artifact'): Place | null =>
  (level !== 'personal' && id.startsWith('personal:') ? null : { level, save: 'artifacts.describe', of: id, name: `the description of ${name}` })
