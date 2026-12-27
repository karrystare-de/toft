// What the shell gives every screen: a list with filters made of `useList` and `useFilters`
// alone, and Global's own pages.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { get, inLevel } from '../src/api'
import { useFilters } from '../src/filters'
import { pageIn } from '../src/levels'
import { useList } from '../src/list'
import { GLOBAL, GROUPS, type Page } from '../src/screens'
import { type Asked, close, later, open, settled } from './page'

const LIBRARY = GROUPS.flatMap((g) => g.screens).find((s) => s.path === 'library') ?? GLOBAL // not built yet
afterEach(() => {
  close()
  delete LIBRARY.pages
})
const page = (path: string, view: Page['view']): [Page] => [{ path, view, title: path }]

interface Row { id: string }
const Library = defineComponent({
  props: { level: { type: String, required: true } },
  setup(props) {
    const { filters, filtered, pick, clear, typing } = useFilters(['type'], ['text'])
    const text = typing('text')
    const list = useList<Row, typeof filters.value>({
      question: () => filters.value,
      ask: (of, before, signal) => get(inLevel(props.level, 'library'), { ...of, before }, signal),
      id: (row) => row.id,
      every: () => 5000,
    })
    return () => [
      h('input', { type: 'search', 'aria-label': 'Find', value: text.value, onInput: (e: Event) => { text.value = (e.target as HTMLInputElement).value } }),
      h('b', { onClick: () => void pick({ type: 'lake' }) }, 'lakes'),
      h('b', { onClick: () => void clear() }, filtered.value ? 'clear' : 'all'),
      h('b', { onClick: () => void list.loadOlder() }, 'older'),
      h('ol', list.rows.value.map((row) => h('li', row.id))),
    ]
  },
})

describe('a list screen', () => {
  const answers = {
    '/api/levels/acme/library': ({ query }: Asked) => {
      const of = [...'FEDCBA'].filter((id) => !query.before || id < query.before)
      return { rows: of.slice(0, 2).map((id) => ({ id: `${query.type ?? ''}${query.text ?? ''}${id}` })), more: true }
    },
  }
  const rows = (shown: { all: (s: string) => HTMLElement[] }) => shown.all('li').map((li) => li.textContent)

  it('keeps its filters in the address, and back gives them with their rows', async () => {
    LIBRARY.pages = page('library', Library)
    const shown = await open('/l/acme/library?type=nothing+it+knows&other=1', answers)
    await shown.click(shown.the('b', 'clear'))
    expect(location.search).toBe('')
    expect(rows(shown)).toEqual(['F', 'E'])
    await shown.click(shown.the('b', 'older'))
    await shown.click(shown.the('b', 'lakes'))
    expect([location.search, rows(shown)]).toEqual(['?type=lake', ['lakeF', 'lakeE']])
    history.back()
    await settled()
    expect([location.search, rows(shown)]).toEqual(['', ['F', 'E', 'D', 'C']])
  })
  it('asks once for what is typed, after a pause, and it is one step back', async () => {
    LIBRARY.pages = page('library', Library)
    const shown = await open('/l/acme/library', answers)
    const steps = history.length
    const field = shown.the('input[type=search]', 'Find') as HTMLInputElement
    for (const text of ['o', 'or', 'ord ']) {
      field.value = text
      field.dispatchEvent(new Event('input'))
      await later(100)
    }
    await later(1000)
    expect(shown.of('/library').map((a) => a.query.text).filter(Boolean)).toEqual(['ord'])
    await shown.type('Find', 'orders')
    expect([location.search, history.state.typed]).toEqual(['', { text: 'orders' }])
    expect(history.length).toBe(steps + 1)
    history.back()
    await settled()
    expect(field.value).toBe('')
    history.forward()
    await settled()
    expect([field.value, rows(shown)]).toEqual(['orders', ['ordersF', 'ordersE']])
  })
  it('has what was typed after a reload, and drops it for a link to the page itself', async () => {
    LIBRARY.pages = page('library', Library)
    const shown = await open('/l/acme/library?type=lake', answers)
    await shown.type('Find', 'orders')
    const { typed } = history.state
    close()
    const again = await open(location.pathname + location.search, answers, typed)
    expect(rows(again)).toEqual(['lakeordersF', 'lakeordersE'])
    await again.click(again.the('b', 'clear'))
    await again.type('Find', 'orders')
    const steps = history.length
    await again.click(again.link('Library')) // of the navigation: the same address
    expect([location.search, rows(again), history.length]).toEqual(['', ['F', 'E'], steps + 1])
    await again.click(again.link('Library')) // nothing is typed now: no step for nothing
    expect(history.length).toBe(steps + 1)
  })
  it.each([['', 'cleared'], ['o', 'cleared'], ['o', 'back']])(
    'what is typed is dropped with the filters: from "%s", %s', async (from, how) => {
      LIBRARY.pages = page('library', Library)
      const shown = await open('/l/acme/library', answers, from ? { text: from } : {})
      if (how === 'back') await shown.click(shown.the('b', 'clear')) // so that back has a text again
      const field = shown.the('input[type=search]', 'Find') as HTMLInputElement
      field.value = 'orders'
      field.dispatchEvent(new Event('input'))
      await later(100) // not yet asked for
      if (how === 'back') history.back()
      else shown.the('b', from ? 'clear' : 'all').click()
      await later(1000)
      expect([field.value, rows(shown)]).toEqual(how === 'back' ? ['o', ['oF', 'oE']] : ['', ['F', 'E']])
    })
})

it('Global opens its own page, and the other screens there still ask for a level', async () => {
  const shown = await open('/global')
  await vi.dynamicImportSettled() // it comes in a file of its own
  await settled()
  expect(shown.the('h1', '').textContent).toBe('Global schedule and metrics')
  close()
  expect((await open('/global/dictionaries')).the('h1', '').textContent).toBe('Dictionaries: pick a level')
  close()
  expect((await open('/global/nowhere')).the('main', '').textContent).toContain('Nothing is at this address')
})

it('a page’s address holds any name as one part of it', () => {
  expect(pageIn('acme', 'runs', 'a/b?c#d')).toBe('/l/acme/runs/a%2Fb%3Fc%23d')
  expect(pageIn(null, 'vault')).toBe('/global/vault')
  expect(pageIn(null)).toBe('/global')
})
