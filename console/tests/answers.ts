// The server's own answers of real runs (answers.json: tests/unit/console/test_answers.py writes
// them, and fails when they differ), held to the page's types.
import type { Counts } from '../src/screens/runs/counts'
import type { Page } from '../src/screens/runs/rows'
import type { Log, Run, RunRow, Session } from '../src/screens/runs/shapes'
import type { Issue } from '../src/api'
import type { Start } from '../src/levels'
import answers from './answers.json'

type Warned = { warnings: Issue[] }
interface Real {
  start: Start
  runs: Page<RunRow> & Warned
  counts: Counts & Warned
  run: Record<keyof typeof answers.run, Run>
  log: Record<keyof typeof answers.log, Log>
  sessions: { sessions: Session[] } & Warned
  refused: { error: Issue }
}
export const REAL: Real = answers
