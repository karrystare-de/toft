// The field for a tag, wherever one is typed: what it offers for what stands at the cursor, how a tag is
// spelled that there is, and its keys (`screens/artifacts/TagField.vue`).
import { afterEach, describe, expect, it } from 'vitest'
import { offered, partAt, spelled, tagsIn } from '../src/screens/artifacts/tagged'
import { artifactOf, REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage, undoneBy } from './page'

afterEach(close)
const AT = '/api/levels/acme'
const known = [['oracle', 9], ['oracle/performance', 4], ['oracle/scn', 2], ['performance', 1], ['q3', 5], ['data-quality', 3], ['Đối soát', 1]].map(([tag, artifacts]) => ({ tag: tag as string, artifacts: artifacts as number }))

describe('what is offered', () => {
  it.each([
    ['ora', ['oracle', 'oracle/performance', 'oracle/scn']], ['ORACLE/P', ['oracle/performance']],
    ['perf', ['performance', 'oracle/performance']], // from its start first, then from behind a `/`
    ['qual', ['data-quality']], ['racle', []], ['formance', []], ['doi', ['Đối soát']], ['zebra', []],
    ['', ['oracle', 'q3', 'oracle/performance', 'data-quality', 'oracle/scn', 'Đối soát', 'performance']], // the most used first
  ])('for “%s”', (typed, tags) => {
    expect(offered(known, typed, [])).toEqual(tags)
  })
  it('is none that is there already, however it is spelled', () => {
    expect(offered(known, 'ora', ['Oracle', 'oracle/scn'])).toEqual(['oracle/performance'])
  })
  it('is for the one that the cursor is in, between two commas', () => {
    const text = 'q3, ora , #scn'
    expect([0, 2, 3, 6, 8, 9, 14].map((at) => partAt(text, at).typed)).toEqual(['q3', 'q3', 'ora', 'ora', 'ora', 'scn', 'scn'])
    expect(partAt('', 0)).toEqual({ from: 0, to: 0, typed: '' })
  })
})
it('a tag is read without its #, once, and none is empty', () => {
  expect(tagsIn(' #q3, orders/eu ,, q3,# ')).toEqual(['q3', 'orders/eu'])
})
it('one that there is keeps its own spelling, and the rest of the text stays as it is', () => {
  expect(spelled(known, 'Q3,  #ORACLE/scn , New One,')).toBe('q3,  oracle/scn, New One,')
  expect(spelled(known, 'q3, new')).toBe('q3, new')
})

describe('the field', () => {
  const linked = artifactOf('linked')
  const { id: ID } = linked.artifact
  const NAME = 'A tag; it may be nested: orders/daily'
  const counts = { counts: known.map(({ tag, artifacts }) => ({ filter: 'tag', value: tag, artifacts })) }
  const show = async (more: Answers = {}): Promise<[ShownPage, string[]]> => {
    const taken: string[] = []
    const page = await open(`/l/acme/artifacts/${ID}`, {
      [`${AT}/artifacts/${ID}`]: linked, [`${AT}/artifacts/${ID}/runs`]: REAL.touched, [`${AT}/artifacts/words`]: REAL.words, [`POST ${AT}/artifacts/${ID}/visit`]: {}, [`${AT}/artifacts/counts`]: counts,
      [`POST ${AT}/artifacts/${ID}/tag`]: ({ body }: Asked) => { taken.push(...(body as { tags: string[] }).tags); return undoneBy() }, ...more,
    })
    await page.press('Alt+G')
    await settled()
    return [page, taken]
  }
  const options = (page: ShownPage) => page.all('[role=option]').map((one) => one.textContent)
  const field = (page: ShownPage) => page.the('input[role=combobox]', NAME) as HTMLInputElement
  it('offers nothing before something is typed, walks with the arrows, and Enter takes the one that is marked', async () => {
    const [page, taken] = await show()
    expect(options(page)).toEqual([])
    await page.fill(NAME, 'perf')
    expect(options(page)).toEqual(['#performance', '#oracle/performance'])
    expect([field(page).getAttribute('aria-expanded'), page.all('[role=option][aria-selected=true]')]).toEqual(['true', []]) // none is marked by itself
    await page.press('ArrowDown')
    await page.press('ArrowDown')
    expect(document.getElementById(field(page).getAttribute('aria-activedescendant') ?? '')?.textContent).toBe('#oracle/performance')
    await page.press('Enter')
    expect([field(page).value, options(page), taken]).toEqual(['oracle/performance', [], []])
    await page.press('Enter')
    expect(taken).toEqual(['oracle/performance'])
  })
  it('makes a new one of what is typed, with Enter alone, though others begin so', async () => {
    const [page, taken] = await show()
    await page.fill(NAME, 'ora')
    await page.press('Enter')
    expect(taken).toEqual(['ora'])
  })
  it('gives one that there is its own spelling', async () => {
    const [page, taken] = await show()
    await page.fill(NAME, 'Oracle')
    await page.press('Enter')
    expect(taken).toEqual(['oracle'])
  })
  it('Esc closes what it offers first, and then the form', async () => {
    const [page] = await show()
    await page.fill(NAME, 'ora')
    await page.press('Escape')
    expect([options(page), field(page).value]).toEqual([[], 'ora'])
    await page.press('Escape')
    expect(page.all('input[role=combobox]')).toEqual([])
  })
  it('takes a click, and shows what a tag hides', async () => {
    const [page] = await show({ [`${AT}/artifacts/counts`]: { counts: [{ filter: 'tag', value: 'x\u202Ey', artifacts: 1 }] } })
    await page.fill(NAME, 'x')
    expect(options(page)).toEqual(['#x⟨202E⟩y'])
    await page.click(page.all('[role=option]')[0] as HTMLElement)
    expect([field(page).value, document.activeElement === field(page)]).toEqual(['x\u202Ey', true])
  })
  it('is a plain field when the tags can’t be read, and asks for them again', async () => {
    let fails = true
    const [page, taken] = await show({ [`${AT}/artifacts/counts`]: () => (fails ? refused(503, 'BUSY', 'busy', 'Wait.') : counts) })
    await page.fill(NAME, 'ora')
    expect(options(page)).toEqual([])
    fails = false
    field(page).blur()
    field(page).focus()
    await later(100)
    await page.fill(NAME, 'orac')
    expect(options(page)).toHaveLength(3)
    expect(taken).toEqual([])
  })
})
