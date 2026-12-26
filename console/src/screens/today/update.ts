// What to tell others of the work: the lines that `day` gives under each head, and the text of those that
// stay ticked. A title stands as its writer has it.
import type { Update } from './shapes'

/** The heads, in their order. */
export const HEADS = [['done', 'Done'], ['in_progress', 'In progress'], ['waiting', 'Waiting'], ['next', 'Next']] as const
export type Head = (typeof HEADS)[number][0]

/** The text of the lines that `has` keeps, as `toft today --standup` prints all of them (`text_of` in
 * plugins/day/src/toft_day/update.py). */
export const updateOf = (update: Pick<Update, Head>, has: (id: string) => boolean = () => true): string => HEADS
  .map(([key, head]) => [head, ...update[key].filter(({ id }) => has(id)).map(({ title }) => `- ${title}`)])
  .filter(({ length }) => length > 1).map((lines) => lines.join('\n')).join('\n\n')
