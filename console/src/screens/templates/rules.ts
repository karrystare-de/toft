// A template's text as its page changes it: what is filled in as a document is made of it, and its
// sections. What is filled in, and when, is the server's rule (`toft_docs.fill_ins`), so that "A new
// one, made now" shows what a new one is.
import { isHeading, partsOf } from '../../editor/sections'

export const FILL_INS = { date: 'The day it is made', title: 'The title it is given', initiative: 'The initiative it is made for' } as const
export type FillIn = keyof typeof FILL_INS
export const NO_INITIATIVE = 'no initiative'
const isOne = (word: string): word is FillIn => Object.hasOwn(FILL_INS, word)
const every = () => /(\\?)\{\{[ \t]*([^{}\r\n]*?)[ \t]*\}\}/g

/** The text of a document that is made of it. Each is filled in once: a title that says `{{date}}`
 * stays as it is typed. */
export const filled = (text: string, given: Readonly<Record<FillIn, string>>): string => text.replace(every(), (all: string, slash: string, word: string) => {
  if (slash) return all.slice(1)
  const said = word.toLowerCase()
  return isOne(said) ? given[said] : all
})
/** The fill-ins it has, each once. */
export const usedIn = (text: string): FillIn[] => {
  const has = new Set([...text.matchAll(every())].filter(([, slash]) => !slash).map(([, , word = '']) => word.toLowerCase()))
  return (Object.keys(FILL_INS) as FillIn[]).filter((name) => has.has(name))
}

/** A change of a part of the text, and where the cursor is after it. */
export interface Change { from: number; to: number; insert: string; cursor: number }
/** The text with it: what the editor makes of it too. */
export const changedBy = (text: string, { from, to, insert }: Change): string => text.slice(0, from) + insert + text.slice(to)

/** How many letters two words share: those of the longest part that both have, and of what is before and after
 * it in each. It is how the server finds a near name (Python's `difflib`), so that both offer the same. */
function shared(one: string, other: string): number {
  let [from, at, most] = [0, 0, 0]
  for (let a = 0; a < one.length; a += 1) {
    for (let b = 0; b < other.length; b += 1) {
      let long = 0
      while (a + long < one.length && one[a + long] === other[b + long]) long += 1
      if (long > most) [from, at, most] = [a, b, long]
    }
  }
  return most && most + shared(one.slice(0, from), other.slice(0, at)) + shared(one.slice(from + most), other.slice(at + most))
}
const likeness = (one: string, other: string): number => 2 * shared(one, other) / (one.length + other.length)
const NEAR = 0.6
const LONGEST = 40
const lineAt = (text: string, at: number): number => text.slice(0, at).split('\n').length

/** The first fill-in that there is none of, and what puts the nearest one there; null when all are known. */
export function unknownIn(text: string): { line: number; word: string; near: FillIn | null; fix: Change | null } | null {
  for (const found of text.matchAll(every())) {
    const [all, slash, word = ''] = found
    if (slash || isOne(word.toLowerCase())) continue
    const [near] = (Object.keys(FILL_INS) as FillIn[]).map((name) => ({ name, like: likeness(name, word.slice(0, LONGEST).toLowerCase()) }))
      .filter(({ like }) => like >= NEAR).sort((a, b) => b.like - a.like)
    const insert = near ? `{{${near.name}}}` : ''
    return { line: lineAt(text, found.index), word, near: near?.name ?? null, fix: near ? { from: found.index, to: found.index + all.length, insert, cursor: found.index + insert.length } : null }
  }
  return null
}

const BARE = /^ {0,3}#{1,6}[ \t]*#*[ \t]*\r?$/
/** The first heading without a name, and what takes its line out. */
export function unnamedIn(text: string): { line: number; fix: Change } | null {
  const lines = text.split('\n')
  const fences = [...partsOf(lines)].flatMap((part) => (isHeading(part) ? [] : [part]))
  let at = 0
  for (const [place, line] of lines.entries()) {
    const start = at
    at += line.length + 1
    if (!BARE.test(line) || fences.some((fence) => fence.at <= start && start <= fence.to)) continue
    const isLast = place === lines.length - 1
    return { line: place + 1, fix: { from: isLast ? Math.max(start - 1, 0) : start, to: isLast ? text.length : at, insert: '', cursor: isLast ? Math.max(start - 1, 0) : start } }
  }
  return null
}

/** One of its sections: a `##` heading, and all that is under it up to the next of those. */
export interface Section { title: string; from: number; to: number }
export function sectionsOf(text: string): Section[] {
  const heads = [...partsOf(text.split('\n'))].filter(isHeading).filter(({ level }) => level <= 2)
  return heads.flatMap(({ level, said, at }, place) => (level === 2 ? [{ title: said, from: at, to: heads[place + 1]?.at ?? text.length }] : []))
}
/** The section whose heading the cursor is on; -1 when it is on none. */
export function headingAt(text: string, cursor: number): number {
  const line = text.slice(0, cursor).lastIndexOf('\n') + 1
  return sectionsOf(text).findIndex(({ from }) => from === line)
}

const cut = (part: string): [said: string, end: string] => {
  const said = part.replace(/\n+$/, '')
  return [said, part.slice(said.length)]
}
/** The section `at` moved one place up or down; null where there is no place. The blank lines stay where
 * they are, so the last one need not end as the others do. */
export function moved(text: string, at: number, by: -1 | 1): Change | null {
  const sections = sectionsOf(text)
  const [first, second] = [sections[Math.min(at, at + by)], sections[Math.max(at, at + by)]]
  if (!first || !second) return null
  const [one, end] = cut(text.slice(first.from, first.to))
  const [other, last] = cut(text.slice(second.from, second.to))
  const before = other + end + text.slice(first.to, second.from)
  return { from: first.from, to: second.to, insert: before + one + last, cursor: first.from + (by === 1 ? before.length : 0) }
}
/** The section `at` taken out. Of the last one, the blank lines before it go too, and the text ends as it did. */
export function without(text: string, at: number): Change | null {
  const one = sectionsOf(text)[at]
  if (!one) return null
  if (one.to < text.length) return { from: one.from, to: one.to, insert: '', cursor: one.from }
  const [before] = cut(text.slice(0, one.from))
  const [, end] = cut(text.slice(one.from))
  return { from: before.length, to: text.length, insert: before && end && '\n', cursor: before.length }
}
/** A section `said`, that was taken out, put in again as the one `at`; or at the end, when there are fewer now. */
export function putIn(text: string, at: number, said: string): Change {
  const to = sectionsOf(text)[at]?.from ?? text.length
  const begins = to && !text.slice(0, to).endsWith('\n') ? '\n\n' : ''
  return { from: to, to, insert: `${begins}${said}${said.endsWith('\n') ? '' : '\n'}`, cursor: to + begins.length }
}
/** One more at the end, whose name is to be typed. */
export function withOneMore(text: string): Change {
  const [before] = cut(text)
  const insert = `${before && '\n\n'}## `
  return { from: before.length, to: text.length, insert, cursor: before.length + insert.length }
}

/** How a line of a document looks, without its signs. */
export interface Shown { is: 'head' | 'title' | 'item' | 'box' | 'code' | 'text'; text: string }
/** The lines of a text as a reader sees them, roughly: what a new document will say, not how. */
export function shownLines(text: string): Shown[] {
  const lines = text.split('\n')
  const parts = [...partsOf(lines)]
  let at = 0
  return lines.map((line) => {
    const start = at
    at += line.length + 1
    if (parts.some((part) => !isHeading(part) && part.at <= start && start <= part.to)) return { is: 'code', text: line }
    const head = parts.find((part) => isHeading(part) && part.at === start)
    if (head && isHeading(head) && /^ {0,3}#/.test(line)) return { is: head.level === 1 ? 'title' : 'head', text: head.said }
    const [, box] = /^\s*[-*+] \[[ x]\] ?(.*)$/i.exec(line) ?? []
    if (box !== undefined) return { is: 'box', text: box }
    const [, item] = /^\s*[-*+] (.*)$/.exec(line) ?? []
    return item === undefined ? { is: 'text', text: line } : { is: 'item', text: item }
  })
}
