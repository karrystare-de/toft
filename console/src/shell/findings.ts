import { shallowReactive } from 'vue'
import { get, inLevel } from '../api'
import { howManyIn } from '../screens/storage/look'
import type { Look } from '../screens/storage/shapes'

/** What the last look of Doctor found in each level that has had one. The navigation shows it, and
 * the pages of Storage, which ask again and again, keep it (`keepFound`). */
export const foundIn = shallowReactive(new Map<string, number>())

export function keepFound(level: string, look: Look | null): void {
  if (look) foundIn.set(level, howManyIn(look))
  else foundIn.delete(level)
}

/** Ask once what is known of a level. Without an answer nothing shows: the page that was opened
 * says what is wrong with its level. */
export async function askFound(level: string): Promise<void> {
  const answer = await get<{ look: Look | null }>(inLevel(level, 'storage', 'doctor')).catch(() => null)
  if (answer?.look && !foundIn.has(level)) keepFound(level, answer.look)
}
