// What the pages do with a runtime only after they showed what it would do, and what they do about a
// finding: a fix that takes something away shows that first too.
import type { Fix } from '../storage/shapes'

export type Would = { operation: 'runtimes.reset' | 'runtimes.remove'; name: string } | { operation: 'runtimes.gc' }
/** The fix as one of those; null for any other, which its own form runs. */
export function wouldOf({ operation, values }: Fix): Would | null {
  if (operation === 'runtimes.gc') return { operation }
  const name = values?.name
  return (operation === 'runtimes.reset' || operation === 'runtimes.remove') && typeof name === 'string' ? { operation, name } : null
}
