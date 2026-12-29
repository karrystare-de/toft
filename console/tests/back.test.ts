import { afterEach, describe, expect, it } from 'vitest'
import { type Asked, close, later, open, row, settled, type ShownPage } from './page'

afterEach(close)
const RUNS = '/api/levels/acme/runs'
const ids = (page: ShownPage) =>
  page.all('tbody tr').map((r) => r.querySelector('a')?.getAttribute('href')?.split('/').pop())

/** A level with these runs, two to a page; it answers nothing while `quiet`. */
function level(first: string) {
  const has = { runs: [...first], quiet: false }
  const said = async () => {
    while (has.quiet) await new Promise((done) => setTimeout(done, 100))
  }
  const answers = {
    [RUNS]: async ({ query }: Asked) => {
      await said()
      const of = has.runs.filter((id, at) => (!query.find || at % 2 === 0) && (!query.before || id < query.before))
      return { runs: of.slice(0, 2).map((id) => row(id)), more: of.length > 2 }
    },
    [`${RUNS}/E`]: () => said().then(() => ({ ...row('E'), artifacts: [], asks_for: [], dates: [], result: null })),
    [`${RUNS}/E/log`]: { log: null, note: null, size: 0, live: false },
  }
  return { has, answers }
}

describe('back', () => {
  it('gives a list as it was left: its rows, and the place in it', async () => {
    const { has, answers } = level('JIHGFEDCBA')
    const page = await open('/l/acme/runs', answers)
    await page.press('Alt+M')
    await page.press('Alt+M')
    expect(ids(page)).toEqual([...'JIHGFE'])
    window.scrollTo(0, 1903)
    await page.click(page.all('tbody a').at(-1) as HTMLElement)
    expect([location.pathname, window.scrollY]).toEqual(['/l/acme/runs/E', 0])

    has.quiet = true // it is there before the server says anything
    await page.press('Alt+ArrowLeft')
    expect(location.pathname).toBe('/l/acme/runs')
    expect(ids(page)).toEqual([...'JIHGFE'])
    expect(window.scrollY).toBe(1903)
    expect(page.text).not.toContain('Asking for')

    has.quiet = false // and goes on from there
    has.runs.unshift('K')
    await later(60_000)
    await page.press('Alt+M')
    expect(ids(page)).toEqual([...'KJIHGFEDC'])
  })
  it('gives the rows of the filters it goes back to, and forward those it left', async () => {
    const { has, answers } = level('JIHGFEDCBA')
    const page = await open('/l/acme/runs', answers)
    await page.press('Alt+M')
    await page.type('Filter runs', 'x')
    await page.press('Alt+M')
    expect(ids(page)).toEqual([...'JHFD'])
    has.quiet = true
    history.back()
    await settled()
    expect(ids(page)).toEqual([...'JIHG'])
    history.forward()
    await settled()
    expect(ids(page)).toEqual([...'JHFD'])
    has.quiet = false
    await later(60_000)
    expect(ids(page)).toEqual([...'JHFD'])
  })
  it('gives nothing to a page opened anew', async () => {
    const { answers } = level('JIHGFEDCBA')
    const page = await open('/l/acme/runs', answers)
    await page.press('Alt+M')
    await page.click(page.all('tbody a').at(-1) as HTMLElement)
    await page.click(page.the('nav a', 'Runs and jobs'))
    expect(ids(page)).toEqual([...'JI'])
  })
  it('gives forward the page that was left', async () => {
    const { has, answers } = level('FEDCBA')
    const page = await open('/l/acme/runs', answers)
    await page.click(page.all('a[href$="/E"]')[0] as HTMLElement)
    await page.press('Alt+ArrowLeft')
    has.quiet = true
    history.forward()
    await settled()
    expect(page.all('h1')[0]?.textContent).toBe('db.query')
  })
})

it('a list that missed more than a page of new runs starts anew: it has no gap', async () => {
  const { has, answers } = level('DCBA')
  const page = await open('/l/acme/runs', answers)
  await page.press('Alt+M')
  expect(ids(page)).toEqual([...'DCBA'])
  has.runs = [...'HGFEDCBA']
  await later(60_000)
  expect(ids(page)).toEqual([...'HG'])
  await page.press('Alt+M')
  expect(ids(page)).toEqual([...'HGFE'])
})
