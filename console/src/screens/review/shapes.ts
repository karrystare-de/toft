// What the console says of a level's Review queue (src/toft/console/screens/review_queue.py).
import type { Capture } from '../inbox/shapes'

export type Why = 'unsorted' | 'questions' | 'stale'
/** An open question of a document. `key`: which it is, wherever it stands by now. `more`: what stands under
 * it. */
export interface Question { line: number; question: string; more: string; key: string }
/** A document with open questions, by the text its page shows. `open`: how many, shown or not. */
export interface Asks { id: string; title: string; kind: string; updated_at: string; open: number; ticked: number; questions: Question[] }
/** What nobody changed for a while. `said_at`: when it was said to be still right, before that. */
export interface Stale { id: string; title: string; type: string; kind: string | null; updated_at: string; said_at: string | null; links: number }
/** `counts`: how many there are of each, shown or not. `days`: after how many something is asked about. */
export interface Found { unsorted: Capture[]; questions: Asks[]; stale: Stale[]; counts: Record<Why, number>; days: number; kinds: string[] }

/** What was said to be still right, and the day it is asked about again. */
export interface SaidRight { id: string; title: string; type: string; again: string; undo?: string }
/** The question that was ticked, and how many of its document are left. */
export interface Ticked { id: string; title: string; question: string; left: number; undo?: string }
