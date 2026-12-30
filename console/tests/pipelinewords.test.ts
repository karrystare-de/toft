// What the pages of the pipelines say of a run and of its steps.
import { describe, expect, it } from 'vitest'
import { type Mine, runOf } from '../src/screens/pipelines/mine'
import type { Answer, Inputs, Line, Run, Step, Went } from '../src/screens/pipelines/shapes'
import { besidesNewer, groupOf, inOrder, inputsOf, isIn, noteOf, resultOf, seconds, stepsOf, toldOf, tookOf, warningsOf } from '../src/screens/pipelines/words'
import { plainly } from '../src/time'
import cases from './inputs.json'

const step = (id: string, op: string, more: Partial<Step> = {}): Step => ({ id, op, inputs: [], sql_sha256: null, args: [], reads: null, writes: null, query: null, makes: null, ...more })
const STEPS = [step('orders', 'lake', { reads: 'sales.orders' }), step('sane', 'check', { inputs: ['orders'] }), step('kept', 'write', { inputs: ['sane'], writes: 'sales.big' })]
const went = (id: string, more: Partial<Went> = {}): Went => ({ id, op: 'x', rows: 1200, first_rows: null, seconds: 0.42, findings: [], error: null, ...more })
const run = (more: Partial<Run> = {}): Run => ({
  run_id: 'R', rev: 2, status: 'success', started_at: '2025-03-04T05:06:07+00:00', finished_at: '2025-03-04T05:07:27+00:00', opened_by: 'cli', notebook: null,
  steps: [], writes: [], error: null, dry_run: false, ...more,
})
const rule = (level: string, violations: number | null = 1) => ({ rule: 2, type: 'unique', level, violations })
const nothing = { errors: [], warnings: [], failed: null, rows: false }
const doc = { steps: STEPS, rev: 0, level: 'acme' }
const saidOf = (of: Run | null, failed?: string) => [...stepsOf(STEPS, of, failed).values()].map(({ state, says, more, found }) => [state, says, more, found].join('|'))

it('a time is said as short as it can be', () => {
  expect([0.04, 0.42, 9.94, 9.96, 59.4, 59.6, 80, 3725].map(seconds)).toEqual(['0.0 s', '0.4 s', '9.9 s', '10 s', '59 s', '1 min 0 s', '1 min 20 s', '1 h 2 min'])
  expect(tookOf(run())).toBe('1 min 20 s')
  // run history says it in its own way, of a run that is not in the run index
  const told = ['140ms', '1.46s', '12s', '1m03s', '2h05m', 'a while'].map((duration) => tookOf(run({ finished_at: null, duration })))
  expect(told).toEqual(['0.1 s', '1.5 s', '12 s', '1 min 3 s', '2 h 5 min', 'a while'])
  expect(tookOf(run({ finished_at: null }))).toBe('')
  expect(tookOf(run({ started_at: '2026-12-22T09:00:01+00:00', finished_at: '2026-12-22T08:00:02+00:00' }))).toBe('') // a clock was put back
})
it('each step says its rows and its time, or what the run found in it', () => {
  const warned = went('sane', { findings: [rule('warn')] })
  const wrote = { step: 'kept', table: 'sales.big', version: 1041, rows: 1 }
  expect(saidOf(run({ steps: [went('orders'), warned, went('kept', { rows: 1 })], writes: [wrote] }))).toEqual([
    'done|1,200 rows|0.4 s|', 'warned|1,200 rows|1 warning|1 rule broken, only a warning', 'done|1 row|0.4 s|sales.big version 1,041',
  ])
})
it('a step that failed says so, and those after it did not run', () => {
  const failed = (more: Partial<Went>) => run({ status: 'failed', steps: [went('orders'), went('sane', { error: { code: 'CHECK_FAILED' }, ...more })] })
  expect(saidOf(failed({ findings: [rule('error'), rule('warn')] }))).toEqual(['done|1,200 rows|0.4 s|', 'failed|failed|0.4 s|1 rule broken', 'skipped|did not run||did not run'])
  expect(saidOf(failed({}))[1]).toBe('failed|failed|0.4 s|CHECK_FAILED')
  expect(saidOf(run({ status: 'cancelled', steps: [went('orders')] })).slice(1)).toEqual(['skipped|stopped||stopped in it', 'skipped|did not run||did not run'])
})
it('a step that could still say that it was stopped is the one the run stopped in, not the next', () => {
  const stopped = went('sane', { rows: null, error: { code: 'DUCKDB_FAILED' } })
  for (const status of ['interrupted', 'cancelled']) {
    expect(saidOf(run({ status, steps: [went('orders'), stopped] }), 'sane')).toEqual(['done|1,200 rows|0.4 s|', 'skipped|stopped|0.4 s|stopped in it', 'skipped|did not run||did not run'])
    expect(toldOf(run({ status, steps: [went('orders'), stopped] }), doc, nothing).text).toMatch(/ Nothing was written\.$/)
  }
  const writing = went('kept', { rows: null, error: { code: 'LAKE_FAILED' } })
  const all = (writes: Run['writes']) => toldOf(run({ status: 'interrupted', steps: [went('orders'), went('sane'), writing], writes }), doc, nothing).text
  expect(all([])).toContain('Whether step kept wrote sales.big is not known here')
  expect(plainly(all([{ step: 'kept', table: 'sales.big', version: 3, rows: 1 }]))).toBe('Started 4 Mar 2025, took 1 min 20 s.')
})
it('a run that failed though no step of it did stopped in the one after the last that ended', () => {
  const crashed = (steps: Went[], more: Partial<Run> = {}) => saidOf(run({ status: 'failed', steps, ...more })).map((each) => each.split('|')[1])
  expect(crashed([went('orders')])).toEqual(['1,200 rows', 'stopped', 'did not run'])
  expect(crashed([])).toEqual(['did not end', 'did not run', 'did not run']) // whether it had begun nobody knows
  expect(crashed([], { refused: true })).toEqual(['did not run', 'did not run', 'did not run'])
})
it('a run that goes on says which step is at work; a dry one says nothing until it ends', () => {
  const going = { status: 'running', finished_at: null, steps: [went('orders')] }
  expect(saidOf(run(going))).toEqual(['done|1,200 rows|0.4 s|', 'running|running||', 'waiting|sales.big||'])
  expect(saidOf(run({ ...going, steps: [], dry_run: true }))).toEqual(['waiting|sales.orders||', 'waiting|||', 'waiting|sales.big||'])
})
it('a dry run says where it read the first rows alone, and that nothing was written', () => {
  const cut = { first_rows: 1000, rows: 1000 }
  expect(saidOf(run({ dry_run: true, steps: [went('orders', cut), went('sane', { ...cut, rows: 7 }), went('kept')] }))).toEqual([
    'cut|first 1,000 rows|0.4 s|', 'cut|7 rows|0.4 s|', 'done|1,200 rows|0.4 s|nothing written',
  ])
})
it('without a run, or without its steps, a step says what it is made of', () => {
  expect(saidOf(null)).toEqual(['waiting|sales.orders||', 'waiting|||', 'waiting|sales.big||'])
  expect(saidOf(run({ steps: null }), 'sane')[1]).toBe('failed|failed||')
})
it('a step that keeps something under a name says that name where it has no rows to tell of', () => {
  const steps = [step('ids', 'slice', { makes: ':ids', reads: 'sales.orders' }), step('least', 'var', { makes: ':least' })]
  const says = (of: Run | null) => [...stepsOf(steps, of).values()].map((one) => one.says)
  expect(says(null)).toEqual([':ids', ':least'])
  expect(says(run({ steps: [went('ids', { rows: 3 }), went('least', { rows: null })] }))).toEqual(['3 rows', ':least'])
})
it('the card says how a run went, what it wrote, and what is lost', () => {
  const wrote = [{ step: 'kept', table: 'sales.big', version: 3, rows: 1 }]
  const head = (of: Run | null, known = {}, more = {}) => {
    const { head: said, text, wrote: tables, wroteSaid, rowsLost, status } = toldOf(of, { ...doc, ...more }, { ...nothing, ...known })
    return plainly([status, said, text, tables.length ? wroteSaid : '', rowsLost].join('|'))
  }
  expect(head(null)).toContain('never|It has never run in acme.|Start with a dry run')
  expect(head(null, {}, { rev: 3 })).toContain('Rev 3 has not run in acme.')
  expect(head(run({ writes: wrote }))).toBe('success|Every step ended well.|Started 4 Mar 2025, took 1 min 20 s.|Wrote|false')
  expect(head(run({ dry_run: true }))).toBe('dry_run|Every step ran, and nothing was written.|Dry run of 4 Mar 2025, took 1 min 20 s.||false')
  expect(head(run({ status: 'cancelled' }))).toBe('cancelled|It was cancelled.|Started 4 Mar 2025, took 1 min 20 s. Nothing was written.||false')
  expect(head(run({ status: 'interrupted', writes: wrote }))).toContain('It was cut off: the process it ran in went away.|Started 4 Mar 2025, took 1 min 20 s.|Already written, and kept:')
  expect(head(run({ status: 'running', steps: [went('orders')] }))).toMatch(/^running\|Running since 4 Mar 2025\.\|Step 2 of 3: sane\./)
  expect(head(run({ status: 'running', dry_run: true }))).toContain('The dry run is going.')

  const broke = run({ status: 'failed', steps: [went('orders'), went('sane', { error: { code: 'CHECK_FAILED' }, findings: [rule('error')] })], writes: wrote })
  expect(head(broke)).toBe('failed|Step sane failed.|Started 4 Mar 2025, took 1 min 20 s.|Already written, and kept:|true')
  expect(head(broke, { rows: true })).toMatch(/false$/) // the page has them
  const warned = (violations: number | null) => run({ steps: [went('orders'), went('sane', { findings: [{ ...rule('warn'), violations }] })] })
  expect([head(warned(2)), head(warned(null)), head(warned(2), { rows: true })].map((one) => one.split('|').at(-1))).toEqual(['true', 'false', 'false']) // one that could not run has none
  expect(head(run({ status: 'failed', dry_run: true, steps: null }), { failed: 'sane', errors: [{ code: 'CHECK_FAILED', message: '' }] })).toBe('failed|Step sane failed.|Dry run of 4 Mar 2025, took 1 min 20 s. Nothing was written.||true')
})
it('the card says where a run stopped, and that nothing was written, only when that is known', () => {
  const wrote = [{ step: 'kept', table: 'sales.big', version: 3, rows: 1 }]
  const said = (of: Partial<Run>) => {
    const { head, text, wrote: tables, wroteSaid } = toldOf(run({ status: 'failed', ...of }), doc, nothing)
    return `${head}${plainly(text).replace(/^(Started|Dry run of) 4 Mar 2025, took 1 min 20 s\./, '')}${tables.length ? ` ${wroteSaid} ${tables.map(({ table }) => table).join()}` : ''}`
  }
  const [one, two] = [[went('orders')], [went('orders'), went('sane')]]
  const three = [...two, went('kept')]
  expect(said({ refused: true })).toBe('It was refused before it began. Nothing was written.')
  expect(said({})).toBe('It failed before its first step ended. Nothing was written.')
  // its process went away while a step ran: the step told of no failure
  expect(said({ steps: one })).toBe('It failed while step sane ran. Nothing was written.')
  expect(said({ steps: three, writes: wrote })).toBe('It failed after its last step. Already written, and kept: sales.big')
  // a write that was made as the process went away is in the table's own history alone
  expect(said({ steps: two })).toBe('It failed while step kept ran. Whether that step wrote sales.big is not known here: the table’s own history says it.')
  expect(said({ status: 'cancelled', steps: two })).toBe('It was cancelled. Whether step kept wrote sales.big is not known here: the table’s own history says it.')
  expect(said({ status: 'interrupted', steps: one })).toBe('It was cut off: the process it ran in went away. Nothing was written.')
  // what neither the index nor the run said
  for (const status of ['failed', 'cancelled']) expect(said({ status, steps: null, writes: null })).toMatch(/^It (failed|was cancelled)\. What it wrote is not known here\.$/)
  expect(said({ steps: null, writes: null, dry_run: true })).toBe('It failed. Nothing was written.')
  expect(said({ status: 'success', steps: null, writes: null })).toBe('It ended: succeeded. What it wrote is not known here.')
})
describe('a run that this page started', () => {
  const wrote = [{ step: 'kept', table: 'sales.big', version: 3, rows: 1 }]
  const none: Answer = { ended: true, run_id: 'R', status: 'failed', errors: [{ code: 'JOB_CANCELLED', message: '' }], warnings: [], rev: null, failed: null, steps: null, writes: null, samples: {}, verdicts: [] }
  const mine = (answer: Partial<Answer>, dry = false): Mine => ({ started: 'S', dry, rev: 2, at: 'then', answer: { ...none, ...answer } })
  const listed = run({ status: 'cancelled', steps: [went('orders'), went('kept')], writes: wrote })
  const so = ({ status, steps, writes, error, refused }: Run) => [status, steps?.length ?? null, writes?.length ?? null, error?.code ?? null, !!refused]

  it('did what the run index has of it, when its own answer tells of nothing', () => {
    expect(so(runOf(mine({}), listed, 'asked'))).toEqual(['cancelled', 2, 1, 'JOB_CANCELLED', false])
    expect(runOf(mine({}), listed, 'asked').rev).toBe(2)
  })
  it('goes on until the list was asked for what it did', () => {
    const before = { ...listed, status: 'running', writes: [] }
    expect(so(runOf(mine({}), before, 'asking'))).toEqual(['running', 2, 0, null, false])
    expect(so(runOf(mine({}), undefined, 'asking'))).toEqual(['running', 0, 0, null, false])
  })
  it('never began, when the list has none of it', () => {
    expect(so(runOf(mine({ errors: [{ code: 'VARIABLE_NOT_GIVEN', message: '' }] }), undefined, 'asked'))).toEqual(['failed', 0, 0, 'VARIABLE_NOT_GIVEN', true])
  })
  it('did nobody knows what, when the list can’t be asked', () => {
    expect(so(runOf(mine({}), undefined, 'lost'))).toEqual(['failed', null, null, 'JOB_CANCELLED', false])
    expect(so(runOf(mine({}), { ...listed, status: 'running', writes: [] }, 'lost'))).toEqual(['failed', null, null, 'JOB_CANCELLED', false])
    expect(so(runOf(mine({}), { ...listed, status: 'running' }, 'lost'))).toEqual(['failed', null, 1, 'JOB_CANCELLED', false])
  })
  it('did the more that its answer or the index tells of, with the columns that its answer alone has', () => {
    const [orders, kept] = [went('orders', { columns: [{ name: 'id', type: 'BIGINT' }] }), went('kept')]
    const both = runOf(mine({ status: 'success', errors: [], steps: [orders, kept], writes: wrote }), { ...listed, status: 'success' }, 'asked')
    expect(so(both)).toEqual(['success', 2, 1, null, false])
    expect(both.steps?.[0]?.columns).toHaveLength(1)
    const behind = runOf(mine({ status: 'success', errors: [], steps: [orders, kept], writes: wrote }), { ...listed, steps: [], writes: [] }, 'asked')
    expect(so(behind).slice(1, 3)).toEqual([2, 1])
    expect(so(runOf(mine({ status: 'success', errors: [], steps: [orders], writes: [] }), undefined, 'asked')).slice(1)).toEqual([1, 0, null, false])
  })
  it('wrote nothing when it was a dry one, whose steps its answer alone has', () => {
    expect(so(runOf(mine({ steps: [went('orders')], writes: [] }, true), undefined, 'asking'))).toEqual(['failed', 1, null, 'JOB_CANCELLED', false])
    expect(so(runOf(mine({}, true), { ...listed, dry_run: true, steps: null, writes: null }, 'asked'))).toEqual(['cancelled', null, null, 'JOB_CANCELLED', false])
  })
})
it('what rules of level warn found is said of a run whose warnings nobody kept', () => {
  const steps = [went('sane', { op: 'check', findings: [rule('warn', 2), rule('error')] }), went('kept', { op: 'write', findings: [rule('warn', null)] }), went('x')]
  expect(warningsOf(run({ steps })).map(({ code, message }) => `${code} ${message}`)).toEqual([
    'CHECK_WARNING step sane (check): rule 2 (unique): 2 violations', 'CONTRACT_WARNING step kept (write): rule 2 (unique)',
  ])
  expect(warningsOf(run({ steps: null }))).toEqual([])
})
it('of a run that may have been a dry one nobody says that it was real', () => {
  const old = run({ status: 'failed', steps: null, writes: null, dry_run: null })
  expect(plainly(toldOf(old, doc, nothing).text)).toBe('Started 4 Mar 2025, took 1 min 20 s. Whether it was a dry run, which writes nothing, is not known here.')
  expect(resultOf(old).text).toBe('failed; whether it was a dry run is not known here')
})
it('the list of runs says what came of each', () => {
  const wrote = ['a', 'b', 'c'].map((name) => ({ step: name, table: `sales.${name}`, version: 1, rows: 1 }))
  const failed = [went('sane', { error: { code: 'X' } })]
  expect([
    run({ writes: wrote }), run({ writes: wrote.slice(0, 2), status: 'failed', steps: failed }), run({ status: 'failed' }), run({ status: 'failed', steps: null, writes: null, dry_run: true }),
    run({ dry_run: true, writes: null }), run(), run({ status: 'running' }), run({ writes: null, steps: null }),
    run({ status: 'failed', refused: true }), run({ status: 'failed', steps: [went('orders')], writes: wrote.slice(0, 1) }), run({ status: 'failed', steps: null, writes: null }),
    run({ status: 'cancelled', writes: wrote.slice(0, 1) }), run({ status: 'cancelled' }), run({ status: 'cancelled', writes: null }),
  ].map((one) => resultOf(one).text)).toEqual([
    'wrote sales.a version 1, sales.b version 1 and sales.c version 1', 'failed in sane; wrote sales.a version 1 and sales.b version 1', 'failed before its first step ended', 'failed',
    'nothing written', 'nothing written', 'not known yet', 'what it wrote is not known here',
    'refused before it began', 'failed after orders; wrote sales.a version 1', 'failed; what it wrote is not known here',
    'wrote sales.a version 1', 'nothing written', 'what it wrote is not known here',
  ])
})
const inputs = (state = 'never_ran', more: Partial<Inputs> = {}): Inputs => ({ state, last_good_at: null, last_good_rev: null, newer: [], not_known: [], after: [], ...more })
describe('what is newer than a pipeline’s last good run read', () => {
  const now = new Date()
  const today = (hour: number) => new Date(now.getFullYear(), now.getMonth(), now.getDate(), hour, 2, 33).toISOString()
  const saidOf = (...given: Parameters<typeof inputs>) => inputsOf(inputs(...given)).map(({ text }) => plainly(text))
  const orders = { table: 'sales.orders', at: today(9) }
  const database = { kind: 'database', name: 'erp', version: null }
  it('is said with the time, or the day, of each table, and how many more there are', () => {
    expect(saidOf('newer', { newer: [orders] })).toEqual(['Inputs newer: sales.orders, today 09:02'])
    expect(saidOf('newer', { newer: [{ table: 'a.b', at: new Date(2025, 2, 4, 5, 6).toISOString() }, { table: 'a.c', at: null }] })).toEqual(['Inputs newer: a.b, 4 Mar 2025; a.c, at a time not known'])
    expect(saidOf('newer', { newer: [1, 2, 3, 4, 5].map((n) => ({ ...orders, table: `s.t${n}` })) })[0]).toMatch(/s\.t3, today 09:02; and 2 more$/)
  })
  it('never hides what is not known, nor says that all is well', () => {
    expect(saidOf('newer', { newer: [orders], not_known: [database], after: ['load'] })).toEqual(['Inputs newer: sales.orders, today 09:02', 'Run first: load', 'Not known: database erp'])
    expect(saidOf('not_known', { not_known: [database, { kind: 'files', name: 'raw', version: null }, { kind: 'steps', name: '', version: null }, database] })).toEqual(['Not known: database erp; files in raw; its steps can’t be read; and 1 more'])
    expect(saidOf('not_known', { not_known: [{ kind: 'of a newer toft', name: 's1', version: null }] })).toEqual(['Not known: step s1'])
    expect(['none_newer', 'never_ran', 'no_good_run', 'in_personal'].flatMap((state) => saidOf(state))).toEqual(['No input is newer', 'Never ran', 'No run ended well', 'Shown in Personal'])
    expect([saidOf('newer'), saidOf('of a newer toft'), saidOf('not_known')]).toEqual([['Not known'], ['Not known'], ['Not known']])
  })
  it('is said in the same words as `toft pipeline list` says it', () => { // the server's test reads the same cases
    const moment = (at: string | null) => at && new Date(at).toISOString() // of the clock of who reads them
    for (const { said, inputs: given, now = cases.now } of cases.cases) {
      const { newer = [], ...rest } = given as Partial<Inputs>
      const told = inputsOf(inputs(given.state, { ...rest, newer: newer.map(({ table, at }) => ({ table, at: moment(at) })) }))
      expect(plainly(told.map(({ text }) => text).join('. '), new Date(now)).replaceAll('’', "'")).toBe(said)
    }
    expect(cases.cases.length).toBeGreaterThan(10)
  })
  it('has a chip of its own, which says what it leaves out', () => {
    const line = (...given: Parameters<typeof inputs>) => ({ last: null, inputs: inputs(...given) }) as Line
    const lines = [line('newer', { newer: [orders], not_known: [database] }), line('not_known', { not_known: [database] }), line('never_ran'), line('no_good_run'), line('other_revision'), line('after', { after: ['a'] }), line('none_newer')]
    expect(lines.map((one) => isIn('newer', one))).toEqual([true, ...Array<boolean>(6).fill(false)])
    expect(besidesNewer(lines)).toBe('Not among these: 1 with an input that is not known, 2 that never ran well, 1 whose last good run was of another revision and 1 after another one that has to run.')
    expect(besidesNewer([line('none_newer')])).toBe('')
  })
})
it('the list has what needs a look first, and Personal’s last', () => {
  const last = (status: string, more = {}) => ({ last: { run_id: 'R', rev: 1, status, started_at: '', finished_at: null, done: 1, failed: null, broken: 0, warned: [], writes: [], error: null, ...more } })
  const line = (name: string, more: Partial<Line> = {}): Line => ({ id: name, name, rev: 1, description: null, saved_at: '', problem: null, steps: 4, reads: [], writes: [], last: null, before: [], inputs: inputs(), ...more })
  const lines = [
    line('personal:x', last('failed')), line('none'), line('well', last('success')), line('off', last('interrupted')), line('goes', last('running')), line('bad', last('failed', { failed: 'sane', broken: 2 })),
  ]
  expect(inOrder(lines).map(({ name }) => name)).toEqual(['bad', 'goes', 'well', 'off', 'none', 'personal:x'])
  expect(lines.map(groupOf)).toEqual(['failed', 'never', 'success', 'stopped', 'running', 'failed'])
  expect(inOrder(lines).map((one) => noteOf(one).text)).toEqual(['in step sane: 2 rules broken', 'step 2 of 4', '', '', 'try a dry run first', 'after 1 step: it failed'])
  const noted = (status: string, more = {}, rev = 1) => noteOf(line('n', { ...last(status, more), rev })).text
  expect(noted('failed', { done: 0, error: { code: 'TABLE_NOT_FOUND' } })).toBe('before its first step ended: TABLE_NOT_FOUND')
  expect(noted('failed', { done: 2, error: { code: 'RUNTIME_CRASHED' } })).toBe('after 2 steps: RUNTIME_CRASHED')
  expect(noted('running', { done: 4 })).toBe('step 4 of 4')
  expect(noted('running', { done: 4 }, 2)).toBe('step 5') // of the revision that runs, which may have others than the latest
  const warned = (...found: [string, number][]) => noteOf(line('w', last('success', { warned: found.map(([name, rules]) => ({ step: name, rules })) })))
  expect(warned(['sane', 2])).toEqual({ text: '2 warnings in step sane', look: 'warned' })
  expect(warned(['a', 1], ['b', 2]).text).toBe('3 warnings in 2 steps')
  expect(noteOf(line('p', { problem: { code: 'X', message: '' } })).look).toBe('broke')
})
