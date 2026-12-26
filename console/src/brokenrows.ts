// A rule that rows break, as an error or a warning tells of it: a load that a contract refused, a
// test of a table, a check in a pipeline. The rows go to the page that asked for them, and nobody
// keeps them.
import type { Issue } from './api'
import type { GridCell } from './components/DataGrid.vue'

const CODES = /^(RULE|CONTRACT|CHECK)_(FAILED|WARNING)$/
export const breaksRule = ({ code }: Pick<Issue, 'code'>): boolean => CODES.test(code)
/** A rule that rows break, with some of them; `violations`: how many do, where that is known. */
export interface Broken { place: number; step?: string; violations: number | null; sample: { columns: string[]; rows: GridCell[][] } }
/** What a page says beside such an error, as the link to them. */
export const areBelow = (rules: { length: number }): string => `The rows that break ${rules.length > 1 ? 'them' : 'it'} are below`
/** What such a hint says to a terminal and a notebook, whose report has the rows. */
const IN_REPORT = /the report's `verdicts` hold(?:\([^)]*\)|[^.;(])*[.;]/i

/** Whether some of the rows that broke it were in a report, for a page that has it no more. */
export const hadRows = (issue: Issue): boolean => breaksRule(issue) && IN_REPORT.test(issue.hint ?? '')
/** The same issue without the words on where a report has the rows: the page says that itself. */
export function besidesReport<T extends Issue>(issue: T): T {
  if (!breaksRule(issue) || !issue.hint) return issue
  const [before = '', after] = issue.hint.split(IN_REPORT)
  if (after === undefined) return issue
  const rest = after.trim()
  const said = [before.trim().replace(/;$/, '.'), rest.charAt(0).toUpperCase() + rest.slice(1)]
  return { ...issue, hint: said.filter(Boolean).join(' ') || null }
}
