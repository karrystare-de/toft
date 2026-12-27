import { afterEach, describe, expect, it } from 'vitest'
import { type Asked, close, counts, later, open, refused } from './page'

afterEach(close)
const SESSIONS = '/api/levels/acme/sessions'
const session = (token: string, more = {}) => ({
  token, tenant: 'acme', environment: 'prod', notebook: 'orders.ipynb', pid: 12,
  opened_at: '2026-12-22T10:00:00+00:00', last_call_at: '2026-12-22T14:00:00+00:00',
  expires_at: '2026-12-23T02:00:00+00:00', status: 'open', closed_at: null, opened_by: 'notebook',
  expired: false, current: false, jobs: [], ...more,
})

it('the tabs count both, whichever is open and whatever its filters', async () => {
  const answers = {
    [SESSIONS]: { sessions: [session('01AAA'), session('01BBB')] },
    '/api/levels/acme/runs/counts': ({ query }: Asked) => counts(query.module ? 3 : 40),
  }
  for (const address of ['/l/acme/runs', '/l/acme/runs?module=db', '/l/acme/sessions']) {
    const page = await open(address, answers)
    expect(page.the('.tabs a', 'Runs').textContent, address).toMatch(/Runs\s*40/)
    expect(page.the('.tabs a', 'Open sessions').textContent, address).toMatch(/Open sessions\s*2/)
    close()
  }
})

describe('the open sessions', () => {
  it('show notebook, tenant, environment, jobs and when they expire', async () => {
    const page = await open('/l/acme/sessions', {
      [SESSIONS]: {
        sessions: [
          session('01AAA', { notebook: '/home/me/work/load.ipynb', jobs: [{ run_id: 'J', operation: 'dataset.load', worker: 'running' }] }),
          session('01BBB', { notebook: null, opened_by: 'script', expired: true, environment: null }),
        ],
      },
    })
    const [first, second] = page.all('tbody tr').map((r) => r.textContent ?? '')
    expect(page.the('tbody span', 'load.ipynb').title).toBe('/home/me/work/load.ipynb')
    for (const part of ['01AAA', 'load.ipynb', 'acme', 'prod', 'dataset.load', 'tomorrow 0']) expect(first).toContain(part)
    expect(first).toMatch(/tomorrow \d\d:00\s*11h00m left/)
    expect(second).not.toContain('left')
    expect(second).toContain('a script')
    expect(second).toContain('expired')
    expect(second).toContain('none running')
    expect(page.link('dataset.load').getAttribute('href')).toBe('/l/acme/runs/J')
  })
  it('say what to do when there are none', async () => {
    const page = await open('/l/acme/sessions', { [SESSIONS]: { sessions: [] } })
    expect(page.text).toContain('No open sessions in acme')
    expect(page.text).toContain('toft.init()')
  })
  it('are finished once that is confirmed, and are gone then', async () => {
    let sessions = [session('01AAA'), session('01BBB', { notebook: 'gone.ipynb' })]
    const page = await open('/l/acme/sessions', {
      [SESSIONS]: () => ({ sessions }),
      [`POST ${SESSIONS}/01BBB/finish`]: () => {
        sessions = sessions.slice(0, 1)
        return { token: '01BBB' }
      },
    })
    await page.click(page.all('tbody tr')[1]?.querySelector('button') as HTMLElement)
    expect(page.the('[role=alertdialog]', '').textContent).toContain('gone.ipynb')
    await later(500) // the question takes no key before
    await page.press('Enter')
    expect(page.of('/01BBB/finish', 'POST')).toHaveLength(1)
    expect(page.all('tbody tr')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toMatch(/Finished.*can't be undone/s)
  })
  it('say why one that is still live is not finished', async () => {
    const page = await open('/l/acme/sessions', {
      [SESSIONS]: { sessions: [session('01AAA')] },
      [`POST ${SESSIONS}/01AAA/finish`]: refused(409, 'SESSION_LIVE', 'it is open in a live process', 'Close it where it runs.'),
    })
    await page.click(page.button('Finish now'))
    await later(500) // the question takes no key before
    await page.press('Enter')
    expect(page.the('.notice', '').textContent).toContain('Close it where it runs.')
    expect(page.all('tbody tr')).toHaveLength(1)
  })
  it('hold the console’s own, which ends with it', async () => {
    const page = await open('/l/acme/sessions', {
      [SESSIONS]: { sessions: [session('01AAA', { current: true, opened_by: 'console', notebook: null })] },
    })
    expect(page.all('tbody tr')[0]?.textContent).toContain('this console')
    expect(page.button('Finish now').getAttribute('aria-disabled')).toBe('true')
    await later(0)
  })
})
