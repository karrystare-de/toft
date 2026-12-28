import { afterEach, describe, expect, it } from 'vitest'
import { type Asked, close, counts, later, open, refused, row } from './page'

afterEach(close)
const RUNS = '/api/levels/acme/runs'
const COUNTS = `${RUNS}/counts`
const ids = (page: { all: (s: string) => HTMLElement[] }) =>
  page.all('tbody tr').map((r) => r.querySelector('a')?.getAttribute('href')?.split('/').pop())
const today = new Date('2026-12-22T15:00:00Z')
const midnight = `${today.getFullYear()}-${today.getMonth() + 1}-${String(today.getDate()).padStart(2, '0')}`

describe('the list of runs', () => {
  it('shows each run: operation, status, started, how long, where, and what started it', async () => {
    const page = await open('/l/acme/runs', {
      [RUNS]: {
        runs: [
          row('C', { status: 'running', duration: '7s', operation: 'dataset.load', about: 'sales.orders', notebook: 'D:\\work\\orders.ipynb' }),
          row('B', { runs_in: 'main', opened_by: 'cli', notebook: null, environment: null, status: 'failed' }),
          row('A', { parent: 'Z', parent_operation: 'etl.run', opened_by: null, notebook: null }),
        ],
        more: false,
      },
      [COUNTS]: counts(3),
    })
    const [load, failed, child] = page.all('tbody tr').map((r) => r.textContent ?? '')
    for (const part of ['running', 'dataset.load', 'sales.orders', '7s', 'runtime spark', 'prod', 'orders.ipynb']) {
      expect(load).toContain(part)
    }
    expect(load).not.toContain('work')
    expect(page.the('tbody span', 'orders.ipynb').title).toBe('D:\\work\\orders.ipynb')
    for (const part of ['failed', 'main', 'the CLI']) expect(failed).toContain(part)
    expect(child).toContain('└')
    expect(child).toContain('in etl.run')
    expect(page.link('dataset.load').getAttribute('href')).toBe('/l/acme/runs/C')
  })
  it('says the code and the first sentence of what went wrong, words in backticks as code', async () => {
    const page = await open('/l/acme/runs', {
      [RUNS]: {
        runs: [
          row('C', { status: 'failed', error_code: 'PROFILE_NOT_FOUND', error: 'no profile `dwh_prod` in <b>acme</b>\u001b[31m' }),
          row('B', { status: 'failed', error_code: 'INTERNAL' }),
          row('A'),
        ],
        more: false,
      },
      [COUNTS]: counts(3),
    })
    const [failed, bare, fine] = page.all('tbody tr').map((r) => r.querySelector<HTMLElement>('.run-error'))
    expect(failed?.textContent?.trim()).toBe('PROFILE_NOT_FOUND no profile `dwh_prod` in <b>acme</b>^[[31m')
    expect(failed?.querySelector('code.said')?.textContent).toBe('`dwh_prod`') // the backticks for a copy
    expect(bare?.textContent?.trim()).toBe('INTERNAL')
    expect(fine).toBeNull()
  })
  it('says what to do when there are none', async () => {
    const page = await open('/l/acme/runs')
    expect(page.text).toContain('No runs in acme yet')
    expect(page.text).toContain('toft --tenant acme storage list')
  })
  it('that ends, or has none, says that older ones were deleted', async () => {
    const gone = 'The runs from before 2026-09-29 14:03:00 were deleted on 2026-12-28 15:20:00 (toft runs gc), but for those that something still needed.'
    let answer: unknown = { runs: [row('A')], more: true }
    const page = await open('/l/acme/runs?status=failed', { [RUNS]: () => answer, [COUNTS]: { ...counts(3), deleted: gone } })
    expect(page.text).not.toContain(gone)
    for (const runs of [[row('A')], []]) {
      answer = { runs, more: false }
      await later(5000)
      expect(page.text).toContain(gone)
      expect(page.text.includes('No run matches these filters')).toBe(!runs.length)
    }
    close()
    expect((await open('/l/acme/runs', { [RUNS]: { runs: [], more: false }, [COUNTS]: counts(0) })).text).not.toContain('deleted')
  })
  it('shows an error with its hint, and keeps what it had', async () => {
    let answer: unknown = { runs: [row('A')], more: false }
    const page = await open('/l/acme/runs', { [RUNS]: () => answer })
    answer = refused(503, 'LEVEL_BUSY', 'acme is busy', 'Wait for its call to end.')
    await later(5000)
    expect(page.the('[role=alert]', 'acme is busy').textContent).toContain('Wait for its call to end.')
    expect(ids(page)).toEqual(['A'])
    answer = { runs: [row('B'), row('A')], more: false }
    await later(5000)
    expect(page.all('[role=alert]')).toEqual([])
    expect(ids(page)).toEqual(['B', 'A'])
  })
})

describe('filters', () => {
  const COUNTED = counts(
    40, ['status', 'success', 38], ['status', 'failed', 2], ['module', 'db', 30], ['module', 'etl', 10],
    ['runtime', 'main', 12], ['runtime', 'spark', 28], ['in_environment', '-', 5], ['opened_by', 'cli', 1],
    ['opened_by', '-', 1],
  )
  it('are sent to the server, counted, and kept in the address', async () => {
    const page = await open('/l/acme/runs', { [COUNTS]: COUNTED })
    expect(page.the('label', 'failed').textContent).toContain('2')
    await page.click(page.the('label', 'failed').querySelector('input') as HTMLElement)
    expect(page.of('/acme/runs').at(-1)?.query).toEqual({ status: 'failed' })
    expect(page.of('/acme/runs/counts').map((asked) => asked.query)).toContainEqual({ status: 'failed' })
    await page.click(page.the('label', 'etl').querySelector('input') as HTMLElement)
    await page.click(page.the('label', 'none').querySelector('input') as HTMLElement)
    await page.click(page.the('label', 'Today').querySelector('input') as HTMLElement)
    await page.click(page.the('label', 'Show child runs').querySelector('input') as HTMLElement)
    expect(page.of('/acme/runs').at(-1)?.query).toEqual({
      status: 'failed', module: 'etl', in_environment: '-', since: midnight, all: 'true',
    })
    const address = location.search
    await page.press('Alt+ArrowLeft')
    expect(page.of('/acme/runs').at(-1)?.query).not.toHaveProperty('all')
    close()
    const again = await open(`/l/acme/runs${address}`, { [COUNTS]: COUNTED })
    expect(again.of('/acme/runs').at(-1)?.query).toMatchObject({ status: 'failed', module: 'etl', all: 'true' })
  })
  it('takes text for an operation, an error, an artifact or a run id, and the keys history keeps', async () => {
    const page = await open('/l/acme/runs')
    expect((page.the('input', 'Filter runs') as HTMLInputElement).placeholder).toBe('Filter by operation, error, artifact or run id')
    await page.type('Filter runs', 'sales.orders')
    expect(page.of('/acme/runs').at(-1)?.query).toEqual({ find: 'sales.orders' })
    await page.type('Filter runs', 'table=sales.orders')
    expect(page.of('/acme/runs').at(-1)?.query).toEqual({ where: 'table=sales.orders' })
  })
  it('typed just before leaving the page are dropped with it', async () => {
    const page = await open('/l/acme/runs')
    const field = page.the('input[type=search]', 'Filter runs') as HTMLInputElement
    field.value = 'late'
    field.dispatchEvent(new Event('input', { bubbles: true }))
    await page.click(page.link('Vault'))
    await later(1000)
    expect(location.pathname + location.search).toBe('/l/acme/vault')
  })
  it('are cleared together, by a key too, when they leave nothing', async () => {
    const page = await open('/l/acme/runs?status=failed&find=x')
    expect(page.text).toContain('No run matches')
    await page.press('Alt+X')
    expect(location.search).toBe('')
    expect(page.of('/acme/runs').at(-1)?.query).toEqual({})
  })
  it('of an address someone wrote are the server’s to refuse', async () => {
    const page = await open('/l/acme/runs?status=nonsense', {
      [RUNS]: refused(400, 'INVALID_PARAMS', '`status` is none of them', 'One of: success, failed.'),
    })
    expect(page.the('[role=alert]', '').textContent).toContain('One of: success, failed.')
  })
})

describe('a long list', () => {
  it('comes a page at a time, and stays loaded while new runs come', async () => {
    let first = [row('E'), row('D')]
    const page = await open('/l/acme/runs', {
      [RUNS]: ({ query }: Asked) =>
        query.before === 'D' ? { runs: [row('C'), row('B')], more: true }
        : query.before === 'B' ? { runs: [row('A')], more: false }
        : { runs: first, more: true },
    })
    expect(ids(page)).toEqual(['E', 'D'])
    await page.press('Alt+M')
    const older = page.button('Older runs')
    older.focus()
    await page.click(older)
    expect(ids(page)).toEqual(['E', 'D', 'C', 'B', 'A'])
    expect(page.text).not.toContain('Older runs')
    expect(document.activeElement?.getAttribute('href')).toBe('/l/acme/runs/A') // the first that came
    first = [row('F'), row('E')]
    await later(5000)
    expect(ids(page)).toEqual(['F', 'E', 'D', 'C', 'B', 'A'])
  })
  // what each question has: every run, or every second one with a text
  const ALL = [...'JIHGFEDCBA']
  const answer = ({ query }: Asked) => {
    const of = ALL.filter((id, at) => (!query.find || at % 2 === 0) && (!query.before || id < query.before))
    return { runs: of.slice(0, 2).map((id) => row(id)), more: of.length > 2 }
  }
  it.each([[10, 50], [50, 10]])('never has older runs of another question: %i and %i ms', async (first, older) => {
    const page = await open('/l/acme/runs', {
      [RUNS]: async (asked: Asked) => {
        await new Promise((done) => setTimeout(done, asked.query.before ? older : first))
        return answer(asked)
      },
    }, { text: 'x' })
    await later(100)
    expect(ids(page)).toEqual(['J', 'H'])
    await page.press('Alt+X') // and before its answer comes:
    await page.press('Alt+M')
    await later(200)
    expect(ids(page)).toEqual(['J', 'I'])
    await page.press('Alt+M')
    await later(200)
    expect(ids(page)).toEqual(['J', 'I', 'H', 'G'])
  })
})

describe('asking again', () => {
  it('never asks twice at once, nor while nobody looks', async () => {
    let now = 0
    let most = 0
    let hidden = false
    const page = await open('/l/acme/runs', {
      [RUNS]: async () => {
        now += 1
        most = Math.max(most, now)
        await new Promise((done) => setTimeout(done, 20_000)) // slower than the interval
        now -= 1
        return { runs: [], more: false }
      },
    })
    await later(120_000)
    expect(most).toBe(1)
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
    hidden = true
    await later(300_000)
    const before = page.asked.length
    await later(600_000)
    expect(page.asked.length).toBe(before)
    hidden = false
    document.dispatchEvent(new Event('visibilitychange'))
    await later(0)
    expect(page.asked.length).toBeGreaterThan(before)
    Reflect.deleteProperty(document, 'hidden')
  })
})

it('shows what another program wrote as text, with nothing in it that acts', async () => {
  const nasty = '<img src=x onerror=alert(1)>\x1b[31m\u202Egpj.exe'
  const page = await open('/l/acme/runs', {
    [RUNS]: {
      runs: [row('A', {
        operation: nasty, about: nasty, module: nasty, runs_in: nasty, environment: nasty,
        notebook: nasty, duration: nasty, parent: 'Z', parent_operation: nasty, status: nasty,
      })],
      more: false,
    },
    [COUNTS]: counts(1, ['module', nasty, 1], ['status', nasty, 1], ['runtime', nasty, 1], ['in_environment', nasty, 1], ['opened_by', nasty, 1]),
  })
  expect(page.all('img')).toEqual([])
  expect(page.text).toContain('<img src=x onerror=alert(1)>^[[31m⟨202E⟩gpj.exe')
  expect(page.shown).not.toMatch(/[\x1b\u202e]/)
})
