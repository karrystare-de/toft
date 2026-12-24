// What the pages of the pipelines say of a run and of its steps.
import { expect, it } from 'vitest'
import type { Line, Run, Step, Went } from '../src/screens/pipelines/shapes'
import { groupOf, inOrder, noteOf, resultOf, seconds, stepsOf, toldOf, tookOf, warningsOf } from '../src/screens/pipelines/words'

const step = (id: string, op: string, more: Partial<Step> = {}): Step => ({ id, op, inputs: [], sql_sha256: null, args: [], reads: null, writes: null, query: null, ...more })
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
it('the card says how a run went, what it wrote, and what is lost', () => {
  const wrote = [{ step: 'kept', table: 'sales.big', version: 3, rows: 1 }]
  const head = (of: Run | null, known = {}, more = {}) => {
    const { head: said, text, wrote: tables, wroteSaid, rowsLost, status } = toldOf(of, { ...doc, ...more }, { ...nothing, ...known })
    return [status, said, text, tables.length ? wroteSaid : '', rowsLost].join('|')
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
  expect(head(run({ status: 'failed' }))).toContain('It failed before its first step.|Started 4 Mar 2025, took 1 min 20 s. Nothing was written.||false')
  expect(head(run({ status: 'failed', dry_run: true, steps: null }), { failed: 'sane', errors: [{ code: 'CHECK_FAILED', message: '' }] })).toBe('failed|Step sane failed.|Dry run of 4 Mar 2025, took 1 min 20 s. Nothing was written.||true')
})
it('what rules of level warn found is said of a run whose warnings nobody kept', () => {
  const steps = [went('sane', { op: 'check', findings: [rule('warn', 2), rule('error')] }), went('kept', { op: 'write', findings: [rule('warn', null)] }), went('x')]
  expect(warningsOf(run({ steps })).map(({ code, message }) => `${code} ${message}`)).toEqual([
    'CHECK_WARNING step sane (check): rule 2 (unique): 2 violations', 'CONTRACT_WARNING step kept (write): rule 2 (unique)',
  ])
  expect(warningsOf(run({ steps: null }))).toEqual([])
})
it('the list of runs says what came of each', () => {
  const wrote = ['a', 'b', 'c'].map((name) => ({ step: name, table: `sales.${name}`, version: 1, rows: 1 }))
  const failed = [went('sane', { error: { code: 'X' } })]
  expect([
    run({ writes: wrote }), run({ writes: wrote.slice(0, 2), status: 'failed', steps: failed }), run({ status: 'failed' }), run({ status: 'failed', steps: null, writes: null, dry_run: true }),
    run({ dry_run: true, writes: null }), run(), run({ status: 'running' }), run({ writes: null, steps: null }),
  ].map((one) => resultOf(one).text)).toEqual([
    'wrote sales.a version 1, sales.b version 1 and sales.c version 1', 'failed in sane; wrote sales.a version 1 and sales.b version 1', 'failed before its first step', 'failed',
    'nothing written', 'nothing written', 'not known yet', '–',
  ])
})
it('the list has what needs a look first, and Personal’s last', () => {
  const last = (status: string, more = {}) => ({ last: { run_id: 'R', rev: 1, status, started_at: '', finished_at: null, done: 1, failed: null, broken: 0, warned: [], writes: [], error: null, ...more } })
  const line = (name: string, more: Partial<Line> = {}): Line => ({ id: name, name, rev: 1, description: null, saved_at: '', problem: null, steps: 4, reads: [], writes: [], last: null, before: [], ...more })
  const lines = [
    line('personal:x', last('failed')), line('none'), line('well', last('success')), line('off', last('interrupted')), line('goes', last('running')), line('bad', last('failed', { failed: 'sane', broken: 2 })),
  ]
  expect(inOrder(lines).map(({ name }) => name)).toEqual(['bad', 'goes', 'well', 'off', 'none', 'personal:x'])
  expect(lines.map(groupOf)).toEqual(['failed', 'never', 'success', 'stopped', 'running', 'failed'])
  expect(inOrder(lines).map((one) => noteOf(one).text)).toEqual(['in step sane: 2 rules broken', 'step 2 of 4', '', '', 'try a dry run first', 'before its first step: it failed'])
  const warned = (...found: [string, number][]) => noteOf(line('w', last('success', { warned: found.map(([name, rules]) => ({ step: name, rules })) })))
  expect(warned(['sane', 2])).toEqual({ text: '2 warnings in step sane', look: 'warned' })
  expect(warned(['a', 1], ['b', 2]).text).toBe('3 warnings in 2 steps')
  expect(noteOf(line('p', { problem: { code: 'X', message: '' } })).look).toBe('broke')
})
