// The rows of the Review queue, and what is said of them.
import { dayOfMoment, shortDay } from '../../days'
import { inWords, visible } from '../../text'
import { ago, midnight } from '../../time'
import type { Capture } from '../inbox/shapes'
import { many } from '../inbox/sorting'
import type { Asks, Found, SaidRight, Stale, Ticked, Why } from './shapes'

/** One thing that waits, for the one reason it is there. */
export type Row = { id: string; name: string; type: string; kind: string | null } & (
  | { why: 'unsorted'; capture: Capture }
  | { why: 'questions'; asks: Asks }
  | { why: 'stale'; stale: Stale }
)
export const rowsOf = ({ unsorted, questions, stale }: Found): Row[] => [
  ...unsorted.map((capture): Row => ({ id: capture.id, name: capture.name, type: capture.type, kind: capture.type === 'document' ? capture.kind : null, why: 'unsorted', capture })),
  ...questions.map((asks): Row => ({ id: asks.id, name: asks.title, type: 'document', kind: asks.kind, why: 'questions', asks })),
  ...stale.map((one): Row => ({ id: one.id, name: one.title, type: one.type, kind: one.kind, why: 'stale', stale: one })),
]

/** A sort of row: `chip` in the filter, `name` over its rows, and what puts one in order. */
export interface Group { why: Why; chip: string; name: string; note: string }
export const groupsOf = (days: number): Group[] => [
  { why: 'unsorted', chip: 'Unsorted', name: 'Unsorted', note: 'captured, and not yet given a kind, a link or an initiative' },
  { why: 'questions', chip: 'Open questions', name: 'With open questions', note: 'a line under “Open questions” is not ticked' },
  { why: 'stale', chip: 'Not looked at', name: `Not looked at for ${many(days, 'day')}`, note: 'say it is still right, change it, or archive it' },
]

/** What it is: the kind of a document, else its type. */
export const whatIs = (row: Row): string =>
  (row.type === 'library_file' ? 'file' : inWords(row.type === 'document' && row.kind ? row.kind : row.type))
/** The moment that its row is about. */
export const momentOf = (row: Row): string =>
  (row.why === 'unsorted' ? row.capture.captured : row.why === 'questions' ? row.asks.updated_at : row.stale.updated_at)
/** How long it waits, and what else its row says of that. */
export function whenOf(row: Row): string {
  const at = momentOf(row)
  if (row.why === 'unsorted') return `captured ${ago(at)}`
  if (row.why === 'questions') return `changed ${ago(at)}${row.asks.ticked ? ` · ${row.asks.ticked} of ${row.asks.ticked + row.asks.open} answered` : ''}`
  return `changed ${ago(at)}, ${dayOfMoment(at)}${row.stale.said_at ? ` · said to be right ${ago(row.stale.said_at)}` : ''}`
}
export const linked = ({ links }: Stale): string =>
  (links ? `${links === 1 ? 'One artifact is' : `${many(links, 'artifact')} are`} linked to it.` : '')

const SHORT = 60 // characters of a title in a notice
const named = (name: string) => `“${visible(name.length > SHORT ? `${name.slice(0, SHORT - 2).trimEnd()}…` : name)}”`
export const archived = ({ name }: Row): string => `${named(name)} is archived (artifacts.set_status).`
export const stillRight = ({ title, again }: SaidRight): string =>
  `${named(title)} is still right. Unless it changes, it is back here on ${shortDay(again, midnight())} (docs.still_right).`
export const ticked = ({ title, left }: Ticked): string =>
  `${left ? `Ticked one; ${many(left, 'question')} ${left === 1 ? 'is' : 'are'} left in ${named(title)}` : `Every question in ${named(title)} is answered`} (docs.tick_question).`
