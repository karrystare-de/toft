// The second of two quick presses of Ctrl+Enter in quick capture: the box is gone by then, and what is
// under it has the focus. It sends nothing there, nor runs anything, nor says yes to a question.
import { afterEach, describe, expect, it } from 'vitest'
import { formOf, madeOf, REAL } from './answers'
import { type Answers, close, later, open, type ShownPage, undoneBy } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const RUN = REAL.run.succeeded
const AT = `${LEVEL}/runs/${RUN.run_id}`
const BEGUN = { problems: [], asks: [], started: 'S1' }
const CAPTURE: Answers = {
  [`POST ${LEVEL}/inbox/line`]: { title: 'Ask Bo', read: [], left: [], read_on: '2026-12-22' },
  [`POST ${LEVEL}/inbox/capture`]: () => ({ ...REAL.inbox.made.note, ...undoneBy() }),
}
/** Capture a thought over what is open there, by the key that the hand presses twice. */
async function capture(page: ShownPage): Promise<void> {
  await page.press('Ctrl+Shift+Space')
  await page.fill('What to capture', 'Ask Bo')
  await page.press('Ctrl+Enter')
  expect(page.all('dialog.capture-box')).toEqual([])
}
const again = (more: Answers = {}) => open(`/l/acme/runs/${RUN.run_id}`, {
  [AT]: RUN, [`${AT}/log`]: REAL.log.none, [`${AT}/rerun`]: madeOf('asks'), [`POST ${AT}/rerun`]: BEGUN,
  [`${LEVEL}/started/S1`]: { operation: 'runs.rerun', ended: false, run_id: null, warnings: [] }, ...CAPTURE, ...more,
})
interface Under { page: ShownPage; keys: string; sent: () => number }
const UNDER: Record<string, () => Promise<Under>> = {
  'a form over the page, half filled in': async () => {
    const page = await again()
    await page.press('Alt+R')
    await page.fill('text', 'half a sentence')
    await later(600)
    return { page, keys: 'Ctrl+Enter', sent: () => page.of('/rerun', 'POST').length }
  },
  'the form of an operation on its page': async () => {
    const page = await open('/l/acme/commands/storage.create', {
      [`${LEVEL}/commands/storage.create`]: formOf('storage.create'), [`POST ${LEVEL}/commands/storage.create/start`]: BEGUN, ...CAPTURE,
    })
    await page.fill('scope', 'ra')
    return { page, keys: 'Ctrl+Enter', sent: () => page.of('/start', 'POST').length }
  },
  'a question that Enter says yes to': async () => {
    const page = await open('/l/acme/sessions', { [`${LEVEL}/sessions`]: REAL.sessions, [`POST ${LEVEL}/sessions/${REAL.sessions.sessions[0]?.token}/finish`]: {}, ...CAPTURE })
    await page.click(page.all('button').find((one) => one.textContent?.includes('Finish now')) as HTMLElement)
    await later(600)
    expect(page.all('dialog[open]').length).toBe(1)
    return { page, keys: 'Enter', sent: () => page.of('/finish', 'POST').length }
  },
}

describe.each(Object.entries(UNDER))('over %s', (_, under) => {
  it.each([0, 150, 400])('the second press, %i ms after it closed, is for nothing', async (gap) => {
    const { page, keys, sent } = await under()
    const had = document.activeElement
    await capture(page)
    expect(document.activeElement).toBe(had)
    if (gap) await later(gap)
    await page.press(keys)
    await later(100)
    expect(sent()).toBe(0)
  })
  it('a key that is held is for nothing until it was let go, however long that takes', async () => {
    const { page, keys, sent } = await under()
    await capture(page)
    for (let i = 0; i < 30; i += 1) {
      await later(30)
      await page.press(keys, undefined, true)
    }
    expect(sent()).toBe(0)
    await page.press(keys)
    await later(100)
    expect(sent()).toBe(1)
  })
  it('one that comes later does what it says', async () => {
    const { page, keys, sent } = await under()
    await capture(page)
    await later(500)
    await page.press(keys)
    await later(100)
    expect(sent()).toBe(1)
  })
})

it('a key that is held comes to no button that has the focus under it, which a browser would press', async () => {
  const page = await again()
  const button = page.all('main button')[0] as HTMLElement
  button.focus()
  await capture(page)
  expect(document.activeElement).toBe(button)
  let came = 0
  button.addEventListener('keydown', (event) => { came += Number(!event.defaultPrevented) })
  for (let i = 0; i < 30; i += 1) {
    await later(30)
    await page.press('Enter', undefined, true)
  }
  expect(came).toBe(0)
  await page.press('Enter')
  expect(came).toBe(1)
})
it('a line of a text is broken by Enter all the same, and another capture is sent at once', async () => {
  const page = await again()
  await page.press('Ctrl+Shift+Space')
  await page.press('Escape')
  const field = document.createElement('textarea')
  document.body.append(field)
  field.focus()
  let came = 0
  field.addEventListener('keydown', (event) => { came += Number(!event.defaultPrevented) })
  await page.press('Enter')
  expect(came).toBe(1)
  field.remove()
  await capture(page)
  await capture(page)
  expect(page.of('/inbox/capture', 'POST').length).toBe(2)
})

it('a double click on Capture presses nothing that is under it', async () => {
  const page = await again()
  let pressed = 0
  await capture(page)
  const under = page.the('h1', '')
  under.addEventListener('click', () => { pressed += 1 })
  under.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 2 }))
  expect(pressed).toBe(0)
  under.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 }))
  expect(pressed).toBe(1)
})
