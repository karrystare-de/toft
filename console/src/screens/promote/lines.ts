// The text of a copy as its page works with it: where each finding stands once the text was
// changed, what the owner changed line by line, and a text that is typed in a field, which knows
// one kind of line end.
import { type Change, changesOf } from '../../editor/differ'
import { visible } from '../../text'
import type { Finding } from './shapes'

/** Lines shown at once: more would keep the browser busy for nothing. */
export const LINES = 400
const LONGEST = 2000 // letters shown of one line

/** A text by its lines, which end as the server has them end. Places and lines are from 0. */
export class Lines {
  readonly text: string
  readonly count: number
  readonly #starts = [0]
  readonly #ends: number[] = []

  constructor(text: string) {
    this.text = text
    for (const end of text.matchAll(/\r\n?|\n/g)) {
      this.#ends.push(end.index)
      this.#starts.push(end.index + end[0].length)
    }
    this.#ends.push(text.length)
    // the end of the last line begins none
    this.count = this.#starts.length - (this.#starts.at(-1) === text.length ? 1 : 0)
  }

  at = (line: number): string => this.text.slice(this.#starts[line], this.#ends[line])
  startOf = (line: number): number => this.#starts[line] ?? this.text.length
  /** The line that `place` is on. */
  of(place: number): number {
    let [low, high] = [0, this.#starts.length]
    while (low < high) {
      const middle = (low + high) >> 1
      if ((this.#starts[middle] as number) <= place) low = middle + 1
      else high = middle
    }
    return low - 1
  }
}

export interface Mark { from: number; to: number }
/** What is left of `findings`, made in the text `was`, in the text as it is `now`: in their order,
 * each where it stands now, and null for one that was changed. */
export function placed(findings: readonly Finding[], was: string, now: string): (Mark | null)[] {
  const changes = was === now ? [] : changesOf(was, now)
  let [at, moved] = [0, 0]
  const found = new Map<Finding, Mark | null>()
  for (const one of [...findings].sort((a, b) => a.start - b.start)) {
    for (; at < changes.length && (changes[at] as Change).to <= one.start; at += 1) moved += grown(changes[at] as Change)
    const next = changes[at]
    found.set(one, next && next.from < one.end ? null : { from: one.start + moved, to: one.end + moved })
  }
  return findings.map((one) => found.get(one) ?? null)
}
const grown = ({ from, to, start, end }: Change): number => end - start - (to - from)

export interface Line {
  number: number
  pieces: { text: string; hit: boolean }[]
}
/** The first `LINES` lines from `first` on, with the `marks` of the text in them. */
export function shownLines(lines: Lines, marks: readonly (Mark | null)[], first: number): Line[] {
  const sorted = marks.filter((mark) => mark !== null).sort((a, b) => a.from - b.from)
  const shown: Line[] = []
  let at = 0
  for (let line = first; line < Math.min(first + LINES, lines.count); line += 1) {
    const [text, start] = [lines.at(line), lines.startOf(line)]
    while (at < sorted.length && (sorted[at] as Mark).to <= start) at += 1
    const here: Mark[] = []
    for (let each = at; each < sorted.length && (sorted[each] as Mark).from < start + text.length; each += 1) {
      const { from, to } = sorted[each] as Mark
      here.push({ from: Math.max(from - start, 0), to: Math.min(to - start, text.length) })
    }
    shown.push({ number: line + 1, pieces: piecesOf(text, here) })
  }
  return shown
}

/** A line in pieces. One that is too long is cut, around its first mark if it has one. */
function piecesOf(line: string, marks: readonly Mark[] = []): Line['pieces'] {
  const first = marks[0]?.from ?? 0
  const begin = line.length > LONGEST && first > LONGEST / 2 ? first - LONGEST / 4 : 0
  const end = Math.min(line.length, begin + LONGEST)
  const pieces: Line['pieces'] = begin ? [{ text: '… ', hit: false }] : []
  let at = begin
  const add = (to: number, hit: boolean) => {
    if (to > at) pieces.push({ text: visible(line.slice(at, to)), hit })
    at = Math.max(at, to)
  }
  for (const mark of marks) {
    add(Math.min(mark.from, end), false)
    add(Math.min(mark.to, end), true)
  }
  add(end, false)
  if (end < line.length) pieces.push({ text: `… (${line.length} letters)`, hit: false })
  return pieces
}

export interface ChangedLine { sign: '+' | '-'; number: number; text: string }
/** The lines that differ between the original and the copy: the first `LINES`, each with its number
 * in the one it is of; and how many came and went. */
export function changedLines(was: string, now: string): { lines: ChangedLine[]; added: number; removed: number } {
  const [old, next] = [new Lines(was), new Lines(now)]
  const lines: ChangedLine[] = []
  let [added, removed] = [0, 0]
  const say = (sign: '+' | '-', of: Lines, from: number, to: number) => {
    for (let line = from; line < to && lines.length < LINES; line += 1) {
      lines.push({ sign, number: line + 1, text: piecesOf(of.at(line)).map(({ text }) => text).join('') })
    }
  }
  for (const { from, to, start, end } of blocks(old, next)) {
    let [a, b, c, d] = [from, Math.min(to, old.count), start, Math.min(end, next.count)]
    while (a < b && c < d && old.at(a) === next.at(c)) { a += 1; c += 1 }
    while (a < b && c < d && old.at(b - 1) === next.at(d - 1)) { b -= 1; d -= 1 }
    removed += b - a
    added += d - c
    // changes near each other come as one: as many lines on both sides were changed one by one
    while (b - a === d - c && a < b) {
      const same = (at: number) => old.at(a + at) === next.at(c + at)
      let many = 1
      while (a + many < b && !same(many)) many += 1
      say('-', old, a, a + many)
      say('+', next, c, c + many)
      while (a + many < b && same(many)) { many += 1; removed -= 1; added -= 1 }
      a += many
      c += many
    }
    say('-', old, a, b)
    say('+', next, c, d)
  }
  return { lines, added, removed }
}
/** What changed in whole lines: up to before `to` in the one, and before `end` in the other. */
function blocks(old: Lines, next: Lines): Change[] {
  const found: Change[] = []
  for (const { from, to, start, end } of changesOf(old.text, next.text)) {
    const one = { from: old.of(from), to: old.of(to) + 1, start: next.of(start), end: next.of(end) + 1 }
    const last = found.at(-1)
    if (last && one.from < last.to) found[found.length - 1] = { ...last, to: one.to, end: one.end }
    else found.push(one)
  }
  return found
}

/** `text` as a field has it: every line ends the same there. */
export const inField = (text: string): string => text.replace(/\r\n?/g, '\n')
/** The text that a field with `typed` in it makes of `text`: its line ends stay where nothing was
 * typed, and what was typed ends its lines as the text does. */
export function fromField(text: string, typed: string): string {
  if (!text.includes('\r')) return typed
  const end = text.includes('\r\n') ? '\r\n' : text.includes('\n') ? '\n' : '\r'
  let [place, passed] = [0, 0] // the same place in `text`, and in the field
  const upTo = (at: number): string => {
    const from = place
    for (; passed < at; passed += 1) place += text.startsWith('\r\n', place) ? 2 : 1
    return text.slice(from, place)
  }
  let made = ''
  for (const one of changesOf(inField(text), typed)) {
    made += upTo(one.from) + typed.slice(one.start, one.end).replace(/\n/g, end)
    upTo(one.to)
  }
  return made + text.slice(place)
}

const LETTER = /[\p{L}\p{N}_]/u
/** `text` with `by` in the place of `whole`, wherever that stands as a word of its own, and in how
 * many places. */
export function replaced(text: string, whole: string, by: string): { text: string; places: number } {
  const literal = whole.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&')
  const [first = '', last = ''] = [[...whole][0], [...whole].at(-1)]
  const before = LETTER.test(first) ? '(?<![\\p{L}\\p{N}_])' : ''
  const after = LETTER.test(last) ? '(?![\\p{L}\\p{N}_])' : ''
  let places = 0
  const now = text.replace(new RegExp(before + literal + after, 'gu'), () => { places += 1; return by })
  return { text: now, places }
}
/** What a cover stands for: `password` of `‹password, covered›`; null for a text that is none. */
export const coveredIn = (text: string): string | null => /^‹([^‹›]*), covered›$/.exec(text)?.[1] ?? null
