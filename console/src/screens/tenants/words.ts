// A promote word list as it is typed: one word a line. The server says what is kept; this only
// says it before, and tells two lists apart.

/** What two words are compared by: promote looks for them in any case. */
const keyOf = (word: string): string => word.normalize('NFC').toLowerCase()

const LINE_END = /\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/ // where Python ends one too
/** The lines of a text that have a word: the server names one it refuses by its place here. */
export const linesOf = (text: string): string[] => text.split(LINE_END).filter((line) => line.trim())

/** The words of a text as the server keeps them: trimmed, and the first of those that are the same. */
export function wordsIn(text: string): string[] {
  const kept = new Map<string, string>()
  for (const line of linesOf(text)) {
    const word = line.normalize('NFC').trim().replace(/\s+/g, ' ')
    if (!kept.has(keyOf(word))) kept.set(keyOf(word), word)
  }
  return [...kept.values()]
}

const SHORT = 3 // a word under so many characters is inside many others
export const isShort = (word: string): boolean => [...word].length < SHORT
/** Whether two lists are one: also another case or order is a change of what the reader sees. */
export const sameWords = (one: readonly string[], other: readonly string[]): boolean =>
  one.length === other.length && one.every((word, at) => word === other[at])

const without = (words: readonly string[], those: readonly string[]): string[] => {
  const keys = new Set(those.map(keyOf))
  return words.filter((word) => !keys.has(keyOf(word)))
}
/** What came to a list, and what went from it, between `before` and `now`. */
export const between = (before: readonly string[], now: readonly string[]) =>
  ({ came: without(now, before), went: without(before, now) })

/** `mine` with what another changed since `before`: what came is in it too, and what went is not. */
export function merged(mine: readonly string[], before: readonly string[], now: readonly string[]): string[] {
  const { came, went } = between(before, now)
  const kept = without(mine, went)
  return [...kept, ...without(came, kept)]
}
