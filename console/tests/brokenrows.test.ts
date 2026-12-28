// A rule that rows break: what its error says, and where the page says the rows are.
import { afterEach, describe, expect, it } from 'vitest'
import { besidesReport, breaksRule } from '../src/brokenrows'
import type { Form, Started } from '../src/screens/search/form'
import { REAL } from './answers'
import kept from './answers.json'
import { type Answers, close, later, open, refused, type ShownPage } from './page'

afterEach(close)

describe('the error of a rule that rows break', () => {
  // word for word as the plugins write them: `quality.py`, `handlers.py` and `report.py`
  const HINTS = [
    ['RULE_FAILED', "The report's `verdicts` hold every rule's result and up to `sample_rows` violating rows each in `sample` (toft dataset check ... --json; from Python, OperationError's .result.report; in a notebook sys.last_value is that error); fix the data, or the rule.", 'Fix the data, or the rule.'],
    ['RULE_WARNING', "A warn-level rule does not fail the call; the report's `verdicts` hold its sample rows.", 'A warn-level rule does not fail the call.'],
    ['CONTRACT_FAILED', "Nothing was written. The report's `verdicts` hold every rule's result and up to `sample_rows` violating rows each (--json; from Python, OperationError's .result.report; in a notebook sys.last_value is that error). Check the table as it is now: toft dataset check sales.orders. Fix the rows, or set other rules: toft dataset contract sales.orders --rules-scope SCOPE --rules-file FILE.", 'Nothing was written. Check the table as it is now: toft dataset check sales.orders. Fix the rows, or set other rules: toft dataset contract sales.orders --rules-scope SCOPE --rules-file FILE.'],
    ['CONTRACT_WARNING', "A warn-level rule does not stop a write; the report's `verdicts` hold its sample rows.", 'A warn-level rule does not stop a write.'],
    ['CHECK_FAILED', "Written before it, and kept: sales.copy version 0. The report's `verdicts` hold each rule's result and some of the rows that break it (--json; from Python, OperationError's .result.report; in a notebook sys.last_value is that error). Fix the rows, or take them out in a step before this one.", 'Written before it, and kept: sales.copy version 0. Fix the rows, or take them out in a step before this one.'],
    ['CHECK_WARNING', "It stops no run; the report's `verdicts` hold some of the rows that break it.", 'It stops no run.'],
  ] as const
  it.each(HINTS)('%s says how to mend it, and not where a report has the rows', (code, hint, left) => {
    expect(besidesReport({ code, message: '1 rule failed: 2 (not_null)', hint })).toEqual({ code, message: '1 rule failed: 2 (not_null)', hint: left })
  })
  it('says the same of each that the server really gave', () => {
    const found: { code: string; message: string; hint: string | null }[] = []
    const walk = (of: unknown): void => {
      if (typeof of !== 'object' || of === null) return
      if ('hint' in of && 'code' in of && breaksRule({ code: String(of.code) })) found.push(of as (typeof found)[0])
      Object.values(of).forEach(walk)
    }
    walk(kept)
    expect(new Set(found.map(({ code }) => code)).size).toBeGreaterThan(2)
    for (const issue of found) expect(besidesReport(issue).hint ?? '').not.toMatch(/verdicts|--json/)
  })
  it('is left as it is where nothing speaks of a report, and any other error always', () => {
    const unable = { code: 'RULE_WARNING', message: 'x', hint: 'Try its rules: toft dataset check sales.orders.' }
    expect(besidesReport(unable)).toBe(unable)
    const other = { code: 'SPACE', message: 'x', hint: "The report's `verdicts` hold it." }
    expect(besidesReport(other)).toBe(other)
    expect(besidesReport({ code: 'RULE_FAILED', message: 'x', hint: "The report's `verdicts` hold it." }).hint).toBeNull()
    expect([breaksRule({ code: 'RULES_FAILED' }), breaksRule({ code: 'CHECK_FAILED_TWICE' })]).toEqual([false, false])
  })
})

const LEVEL = '/api/levels/acme'
const { refused: WRITE, check: CHECK, form, again: AGAIN } = REAL.lakes.broken
const FORM = Object.fromEntries(Object.entries(form).filter(([key]) => !['again', 'values', 'added', 'wrong', 'saved_at'].includes(key))) as unknown as Form
const BEGUN = { problems: [], asks: [], started: 'S1' }
const BELOW = 'The rows that break it are below'
const textOf = (element: Element | null | undefined) => (element?.textContent ?? '').replace(/\s+/g, ' ').trim()
const cellsOf = (page: ShownPage, grid: string) => page.all(`[role=grid][aria-label="${grid}"] .grid-row [role=gridcell]`).map(textOf)
/** What the reader is taken to, and where the page was moved to. */
const reached = () => textOf(document.activeElement)
/** An answer in which rows break two rules, one of them of a step of a pipeline. */
const TWO: Started = {
  ...AGAIN, status: 'failed', warnings: [],
  errors: [{ code: 'RULE_FAILED', message: '2 rules failed: rule 1 (unique): 1200 violations, rule 2 (not_null): 1 violation', hint: "The report's `verdicts` hold every rule's result (toft dataset check ... --json); fix the data, or the rule.", field: null }],
  broken: [
    { place: 1, violations: 1200, sample: { columns: ['id'], rows: [['9007199254740993'], ['7']] } },
    { place: 2, step: 'sane', violations: 1, sample: { columns: ['id', 'name'], rows: [['8', null]] } },
  ],
}

describe('the page of a tool that tested data', () => {
  const show = async (answer: Started) => {
    const page = await open('/l/acme/commands/dataset.check', {
      [`${LEVEL}/commands/dataset.check`]: FORM, [`POST ${LEVEL}/commands/dataset.check/start`]: BEGUN, [`${LEVEL}/started/S1`]: answer, [`POST ${LEVEL}/started/S1/left`]: {},
    })
    await page.click(page.button('Run'))
    await later(500)
    return page
  }
  it('says that the rows are below, and takes the reader to them', async () => {
    const page = await show(TWO)
    const result = page.the('section.card', 'RULE_FAILED')
    expect(textOf(result)).toMatch(/How to fix: Fix the data, or the rule\. ?The rows that break them are below/)
    expect(cellsOf(page, 'Rows that break rule 1')).toEqual(['9007199254740993', '7'])
    expect(cellsOf(page, 'Rows that break rule 2 of step sane')).toEqual(['8', 'null'])
    expect(page.text).toContain('run history keeps none')
    await page.click(page.button('The rows that break them are below'))
    expect(reached()).toBe('Rows that break rule 1 the first 2 of 1,200')
  })
  it('says it of one rule, also of a warning, and leaves the rows out of the table of verdicts', async () => {
    const page = await show(AGAIN)
    expect(textOf(page.the('.warnings', 'RULE_WARNING'))).toMatch(/How to fix: A warn-level rule does not fail the call\.$/)
    expect(page.button(BELOW)).toBeTruthy()
    expect(cellsOf(page, 'Rows that break rule 3')).toEqual(['3'])
    expect(page.all('th').map(textOf)).not.toContain('sample')
  })
  it('says nothing of rows where none came, and keeps the words on the verdicts', async () => {
    const page = await show({ ...TWO, broken: [] })
    expect(page.text).toMatch(/report's `?verdicts`? hold every rule's result/)
    expect(page.text).not.toContain('are below')
  })
})

describe('the page of a run whose rows broke a rule', () => {
  const show = (run: typeof CHECK, more: Answers = {}) => open(`/l/acme/runs/${run.run_id}`, {
    [`${LEVEL}/runs/${run.run_id}`]: run, [`${LEVEL}/runs/${run.run_id}/log`]: REAL.log.none, [`${LEVEL}/runs/${run.run_id}/rerun`]: form,
    [`POST ${LEVEL}/runs/${run.run_id}/rerun`]: BEGUN, [`${LEVEL}/started/S1`]: AGAIN, [`POST ${LEVEL}/started/S1/left`]: {}, ...more,
  })
  const SEE = 'Check again to see them'
  const NONE = 'Run history keeps no rows, so those that broke the rule are not here.'
  const resultOf = (page: ShownPage) => textOf(page.the('section.card', 'Result'))
  it('of a check has a button that checks again, and shows the rows on the page', async () => {
    const page = await show(CHECK)
    expect(resultOf(page)).toContain(NONE)
    expect(page.text).not.toMatch(/verdicts. hold/)
    expect(page.text).not.toContain('are below')
    await page.click(page.button(SEE))
    await later(500)
    expect(page.of('/rerun', 'POST').map(({ body }) => body)).toEqual([{ params: {}, once: expect.any(String) }])
    const checked = page.the('section.card', 'Checked again')
    expect(checked.getAttribute('aria-label')).toBe('Checked again')
    expect(cellsOf(page, 'Rows that break rule 3')).toEqual(['3'])
    await page.click(page.button(BELOW))
    expect(reached()).toBe('Rows that break rule 3 1')
    expect(page.link('Open its run').getAttribute('href')).toBe(`/l/acme/runs/${AGAIN.run_id}`)
    expect(page.all('.notice')).toEqual([]) // the page says how it ended
    const asked = page.of('/started/S1').length
    await later(3000)
    expect(page.of('/started/S1')).toHaveLength(asked)
  })
  it('says while the check goes on that it does, and why nothing comes of it', async () => {
    const going: Started = { operation: 'runs.rerun', ended: false, run_id: null, warnings: [] }
    const page = await show(CHECK, { [`${LEVEL}/started/S1`]: going })
    await page.click(page.button(SEE))
    await later(500)
    expect(textOf(page.the('section.card', 'Checked again'))).toContain('dataset.check is running')
    page.answers[`${LEVEL}/started/S1`] = refused(404, 'STARTED_NOT_FOUND', 'the console holds it no more', 'Look in Runs.')
    await later(1500)
    expect(textOf(page.the('section.card', 'Checked again'))).toContain('the console holds it no more')
  })
  it('asks first for the rules that history never keeps', async () => {
    const page = await show(CHECK, { [`${LEVEL}/runs/${CHECK.run_id}/rerun`]: { ...form, again: [{ field: 'rules', why: 'bind values, which run history never keeps', badge: 'never kept', left: null, marked: false }] } })
    await page.click(page.button(SEE))
    expect(page.the('dialog', 'Re-run dataset.check')).toBeTruthy()
    expect(page.of('/rerun', 'POST')).toEqual([])
  })
  it('of a write says to make it again where its rows are, and keeps the words on its report', async () => {
    const page = await show(WRITE)
    expect(textOf(page.the('section.card', 'CONTRACT_FAILED'))).toContain(`${NONE} Make the call again where it was made: what it answers there has them.`)
    expect(page.text).toContain('OperationError')
    expect(page.all('button').map(textOf).join()).not.toContain('to see them')
  })
  it('of a pipeline leads to its page, where a dry run shows them, and of a part of a run to that run', async () => {
    const errors = [{ code: 'CHECK_FAILED', message: 'step `sane` (check): 1 rule failed', hint: "The report's `verdicts` hold each rule's result and some of the rows that break it. Fix the rows." }]
    const run = { ...CHECK, operation: 'pipeline.run', params: { name: 'personal:year' }, result: { ...CHECK.result, warnings: [], errors } } as typeof CHECK
    const page = await show(run)
    expect(page.link('A dry run on its pipeline’s page shows them').getAttribute('href')).toBe(`/l/acme/pipelines/personal%3Ayear?run=${run.run_id}`)
    expect(textOf(page.the('.error', 'CHECK_FAILED'))).toMatch(/How to fix: Fix the rows\.$/)
    close()
    const part = await show({ ...run, parent_run_id: 'PARENT' })
    expect(textOf(part.the('section.card', 'CHECK_FAILED'))).toContain(`${NONE} The run it is part of says how to see them.`)
    expect(part.link('The run it is part of').getAttribute('href')).toBe('/l/acme/runs/PARENT')
  })
  it('says nothing of rows for a rule that could not be run, nor for another error', async () => {
    const result = { ...CHECK.result, warnings: [{ code: 'RULE_WARNING', message: 'x', hint: 'Try the rules to see why.' }], errors: [{ code: 'DISK_FULL', message: 'x', hint: 'Make room.' }] }
    const page = await show({ ...CHECK, result } as typeof CHECK)
    expect(page.text).not.toContain('keeps no rows')
  })
})
