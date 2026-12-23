// A unified diff (the server's, `toft.core.diff`) as the lines a viewer shows.

export interface DiffLine {
  sign: '+' | '-' | ' '
  /** Its number in the first text and in the second; null where it is not in it. */
  was: number | null
  now: number | null
  text: string
}
/** Lines that follow each other: between two of them are lines that did not change. */
export type Hunk = DiffLine[]

const HEAD = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/
const NO_NEWLINE = '\\'

export function hunksOf(diff: string): Hunk[] {
  const hunks: Hunk[] = []
  let [was, now] = [0, 0]
  for (const line of diff.replace(/\n$/, '').split('\n')) {
    const head = HEAD.exec(line)
    if (head) {
      ;[was, now] = [Number(head[1]), Number(head[2])]
      hunks.push([])
      continue
    }
    const hunk = hunks.at(-1)
    const [sign, text] = [line.charAt(0), line.slice(1)]
    if (!hunk || sign === NO_NEWLINE) continue // the two header lines; what the server says of an end
    if (sign === '+') hunk.push({ sign, was: null, now: now++, text })
    else if (sign === '-') hunk.push({ sign, was: was++, now: null, text })
    else hunk.push({ sign: ' ', was: was++, now: now++, text })
  }
  return hunks
}

/** `3 lines added, 1 removed`. */
export function changeSaid(added: number | null, removed: number | null): string {
  if (!added && !removed) return ''
  const lines = (n: number) => `${n} line${n === 1 ? '' : 's'}`
  if (!added) return `${lines(removed ?? 0)} removed`
  return removed ? `${lines(added)} added, ${removed} removed` : `${lines(added)} added`
}
