// Where two texts differ. Both as the editor counts: in UTF-16, and no letter cut in two.

/** `from` to `to` of the one text has `start` to `end` of the other in its place. */
export interface Change { from: number; to: number; start: number; end: number }

const isHigh = (unit: number) => unit >= 0xd800 && unit < 0xdc00
const isLow = (unit: number) => unit >= 0xdc00 && unit < 0xe000

/** The one change that makes `next` of `now`: the shortest that does. */
export function changeOf(now: string, next: string): Change {
  const most = Math.min(now.length, next.length)
  let from = 0
  while (from < most && now.charCodeAt(from) === next.charCodeAt(from)) from += 1
  if (from > 0 && isHigh(now.charCodeAt(from - 1))) from -= 1
  let after = 0
  while (after < most - from && now.charCodeAt(now.length - 1 - after) === next.charCodeAt(next.length - 1 - after)) after += 1
  if (after > 0 && isLow(now.charCodeAt(now.length - after))) after -= 1
  return { from, to: now.length - after, start: from, end: next.length - after }
}

/** The changes that make `next` of `now`, in order: the lines that each has once, and that come in
 * the same order in both, stay. */
export function changesOf(now: string, next: string): Change[] {
  const { from, to, start, end } = changeOf(now, next)
  const found: Change[] = []
  let [at, other] = [from, start] // up to where both are done
  const upTo = (nowTo: number, nextTo: number) => {
    const one = changeOf(now.slice(at, nowTo), next.slice(other, nextTo))
    if (one.to > one.from || one.end > one.start) found.push({ from: at + one.from, to: at + one.to, start: other + one.start, end: other + one.end })
  }
  for (const [mine, its, length] of staying(now.slice(from, to), next.slice(start, end))) {
    upTo(from + mine, start + its)
    ;[at, other] = [from + mine + length, start + its + length]
  }
  upTo(to, end)
  return found
}

/** The lines that stay: where each begins in the one and in the other, and its length. */
function staying(now: string, next: string): [mine: number, its: number, length: number][] {
  const mine = once(now)
  const its = once(next)
  const both = [...its].filter(([line, at]) => at >= 0 && (mine.get(line) ?? -1) >= 0)
    .map(([line, at]): [number, number, number] => [mine.get(line) as number, at, line.length])
  // the longest run of them that goes up in `now` too, as cards are laid in piles
  const tops: number[] = [] // of each pile: which of `both` lies on it
  const under: number[] = []
  both.forEach(([at], one) => {
    let [low, high] = [0, tops.length]
    while (low < high) {
      const middle = (low + high) >> 1
      if ((both[tops[middle] as number] as [number, number, number])[0] < at) low = middle + 1
      else high = middle
    }
    under[one] = tops[low - 1] ?? -1
    tops[low] = one
  })
  const found: [number, number, number][] = []
  for (let one = tops.at(-1) ?? -1; one >= 0; one = under[one] as number) found.push(both[one] as [number, number, number])
  return found.reverse()
}
/** Where each line begins, in order; -1 for one that comes twice, and for an empty one. */
function once(text: string): Map<string, number> {
  const found = new Map<string, number>()
  let at = 0
  for (const line of text.split('\n')) {
    found.set(line, line && !found.has(line) ? at : -1)
    at += line.length + 1
  }
  return found
}
