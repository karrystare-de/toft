// Each page with what the real server answers of real runs (answers.ts).
import { afterEach, describe, expect, it } from 'vitest'
import { artifactOf, formOf, REAL, TASKS, taskOf } from './answers'
import { type Answers, close, open, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const ANSWERS: Answers = {
  '/api/start': REAL.start,
  [`${LEVEL}/runs`]: REAL.runs,
  [`${LEVEL}/runs/counts`]: REAL.counts,
  [`${LEVEL}/sessions`]: REAL.sessions,
}
const logOf = (name: string) =>
  name === 'running' ? REAL.log.live : name === 'child' ? REAL.log.of_a_child : REAL.log.none
const showRun = async (name: keyof typeof REAL.run) => {
  const run = REAL.run[name]
  const at = `${LEVEL}/runs/${run.run_id}`
  return open(`/l/acme/runs/${run.run_id}`, { ...ANSWERS, [at]: run, [`${at}/log`]: logOf(name) })
}

describe('what the server really answers', () => {
  it('shows as a list with each run in it, and goes on being asked', async () => {
    const page = await open('/l/acme/runs?children=1', ANSWERS)
    const rows = page.all('tbody tr').map((r) => r.textContent ?? '')
    expect(rows).toHaveLength(REAL.runs.runs.length)
    const [lost] = rows.filter((r) => r.includes('db.list') && !r.includes('in db.list'))
    expect(lost).toContain('no runtime reached')
    expect(rows.join(' ')).not.toMatch(/null|undefined/)
    expect(page.the('label', 'failed').textContent).toContain('3')
  })
  it.each(Object.keys(REAL.run) as (keyof typeof REAL.run)[])('shows as the page of a run: %s', async (name) => {
    const page = await showRun(name)
    const run = REAL.run[name]
    expect(page.the('h1', '').textContent).toContain(run.operation)
    expect(page.text).not.toMatch(/runtime null|undefined/)
    for (const { message } of run.result?.errors ?? []) expect(page.text).toContain(message)
    for (const child of run.children) expect(page.link(child.operation)).toBeTruthy()
    expect(page.all('[data-artifact]')).toHaveLength(run.artifacts.length)
  })
  it('says that a run got to no runtime, and that an artifact is gone', async () => {
    expect((await showRun('reached_no_runtime')).the('section.card', 'Summary').textContent).toContain('no runtime reached')
    close()
    expect((await showRun('artifact_gone')).the('[data-artifact]', '').textContent).toContain('gone')
  })
  it('shows as the open sessions', async () => {
    const page = await open('/l/acme/sessions', ANSWERS)
    expect(page.all('tbody tr')).toHaveLength(REAL.sessions.sessions.length)
    expect(page.text).toContain('load.ipynb')
  })
  it.each(Object.keys(REAL.artifact) as (keyof typeof REAL.artifact)[])('shows as the page of an artifact: %s', async (name) => {
    const shown = artifactOf(name)
    const at = `${LEVEL}/artifacts/${shown.artifact.id}`
    const page = await open(`/l/acme/artifacts/${shown.artifact.id}`, { [at]: shown, [`${at}/runs`]: REAL.touched, [`${LEVEL}/artifacts/words`]: REAL.words, [`POST ${at}/visit`]: {} })
    expect(page.the('h1', '').textContent).toBe(shown.artifact.name)
    expect(page.all('.link')).toHaveLength(shown.links.length)
    expect(page.text).not.toMatch(/null|undefined/)
    if (shown.superseded_by) expect(page.the('dd a', '').textContent).toBe(shown.superseded_by.name)
  })
  it.each(Object.keys(REAL.forms) as (keyof typeof REAL.forms)[])('shows as the form of an operation: %s', async (name) => {
    const page = await open(`/l/acme/commands/${name}`, { [`${LEVEL}/commands/${name}`]: formOf(name) })
    const asked = formOf(name).fields.filter((field) => field.asked && field.name !== 'dry_run')
    expect(page.all('.param').length).toBeGreaterThanOrEqual(asked.length)
    expect(page.text).not.toMatch(/\bnull\b|undefined/)
  })
  it('shows as tasks on a board and in a list', async () => {
    const whole = TASKS.tasks.filter((task) => !task.parent_id)
    for (const [show, each] of [['', '.task-card'], ['?show=list', 'tbody tr']] as const) {
      const page = await open(`/l/acme/tasks${show}`, { [`${LEVEL}/tasks`]: TASKS })
      expect(page.all(each)).toHaveLength(whole.length)
      for (const { title } of whole) expect(page.text).toContain(title.replace('personal:', ''))
      expect(page.all('main b b, main .strong b')).toEqual([])
      expect(page.text).not.toMatch(/\bnull\b|undefined|NaN/)
      close()
    }
  })
  it.each(Object.keys(REAL.tasks.page) as (keyof typeof REAL.tasks.page)[])('shows as the page of a task: %s', async (name) => {
    const task = taskOf(name)
    const page = await open(`/l/acme/tasks/${encodeURIComponent(task.id)}`, { [`${LEVEL}/tasks/${encodeURIComponent(task.id)}`]: task })
    expect(page.the('h1', '').textContent).toBe(task.title.replace('personal:', ''))
    expect(page.all('.sub')).toHaveLength(task.subtasks.length)
    expect(page.all('.link')).toHaveLength(task.links.length)
    expect(page.text).not.toMatch(/\bnull\b|undefined|NaN/)
  })
  it('shows a refusal with its hint', async () => {
    const page = await open('/l/acme/runs/X', {
      ...ANSWERS, [`${LEVEL}/runs/X`]: () => new Response(JSON.stringify(REAL.refused), { status: 404 }),
    })
    expect(page.the('[role=alert]', 'RUN_NOT_FOUND').textContent).toContain('toft runs list')
    await settled()
  })
})
