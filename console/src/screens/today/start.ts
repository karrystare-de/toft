// What "Start here" is made of, on Today and on the tenant's own page: the day's part `start`
// (`plugins/day`, start.py), which only an active tenant has.
import { inLevel, post } from '../../api'
import { number } from '../../text'
import { usePart } from './parts'
import type { Start, StartAnswer, StartLine } from './shapes'

/** Milliseconds until it is asked again: a line is ticked by what is there, whoever made it. */
const EVERY = 30_000
const WHEN_HIDDEN = 600_000 // nothing of it shows, and a backup may be on a disk that sleeps
const WHEN_NOT_KNOWN = 15_000 // as of any part of the day: what kept it may be over
export const useStart = (level: string) =>
  usePart<'start', Start, StartAnswer>(
    'start', inLevel(level, 'today', 'start'), 'the day: start', ({ is }) => (is && (!is.shows || is.put_away) ? WHEN_HIDDEN : EVERY), undefined,
    ({ is }) => (is?.put_away ? WHEN_HIDDEN : WHEN_NOT_KNOWN),
  )
/** Dismiss the card, or have it back. The level keeps that, as it keeps how its screens were left. */
export const putAway = (level: string, is: boolean) => post<{ put_away: boolean }>(inLevel(level, 'today', 'start'), { put_away: is })

/** What there is of a line, in words: the names it says, how many more, and what is said of them. */
export const thereOf = ({ names, total, note }: StartLine): string =>
  [names.join(', ') + (total > names.length ? ` and ${number(total - names.length)} more` : ''), note].filter(Boolean).join(', ')
/** A sentence of it, which the server says as part of one. */
export const sentence = (text: string): string => `${text.charAt(0).toUpperCase()}${text.slice(1)}${/[.!?]$/.test(text) ? '' : '.'}`
