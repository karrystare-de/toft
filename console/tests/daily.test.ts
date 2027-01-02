// The daily log (screen 11), with the server's own answers: today's log and the days beside it, and
// the lines of the last log that go into today's when its reader says so.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { keepers } from '../src/screens/documents/keeper'
import type { Day } from '../src/screens/daily/shapes'
import type { Document } from '../src/screens/documents/shapes'
import type { Task } from '../src/screens/tasks/tasks'
import { artifactOf, REAL } from './answers'
import { type Answers, type Asked, close, focused, later, open, refused, settled, type ShownPage, START, undoneBy } from './page'

const { daily: DAILY } = REAL
const AT = '/api/levels/acme'
const ID = DAILY.offered.id as string
const FRIDAY = DAILY.earlier.id as string
const NEW = '- [ ] Draft the <b>grants</b>'
const CARRIED = DAILY.carried.runs_made?.[0]?.run_id ?? ''
const STARTED = DAILY.started.runs_made?.[0]?.run_id ?? ''
let day: Day
let log: Document & { text: string }

/** A server of Monday's log, and Friday's: it takes texts, and carries lines over. */
function served(first: Day = DAILY.offered, more: Answers = {}): Answers {
  day = first
  log = { ...DAILY.log, text: '## Plan\n', edit: 1, latest: 1 }
  const said = () => ({ kept: true, edit: log.edit, draft: log.draft, draft_at: null, latest: log.latest })
  const put = (text: string) => { log = { ...log, text, edit: log.edit + 1 } }
  const shown = (one: () => Document & { text: string }) => ({ query }: Asked) => (query.unless_edit === String(one().edit) ? { ...one(), text: null } : one())
  return {
    [`${AT}/daily/today`]: () => day,
    [`${AT}/daily/2026-12-14`]: () => day, // which its page asks for from then on
    [`${AT}/daily/2026-12-11`]: DAILY.earlier,
    [`${AT}/daily/due`]: REAL.due,
    [`${AT}/artifacts/${ID}`]: { ...artifactOf('linked'), artifact: { ...artifactOf('linked').artifact, id: ID, type: 'document' } },
    [`${AT}/artifacts/${FRIDAY}`]: artifactOf('linked'),
    [`${AT}/documents/words`]: REAL.documents.words,
    [`${AT}/documents/${ID}`]: shown(() => log),
    [`${AT}/documents/${FRIDAY}`]: { ...DAILY.log, id: FRIDAY, title: 'Daily log 2026-12-11' },
    [`POST ${AT}/documents/${ID}/draft`]: ({ body }: Asked) => { put((body as { text: string }).text); return said() },
    [`POST ${AT}/documents/${ID}/save`]: ({ body }: Asked) => {
      const { text } = body as { text?: string }
      if (text !== undefined && text !== log.text) put(text)
      log = { ...log, latest: log.latest + 1 }
      return { ...REAL.documents.saved, ...said(), version: log.latest }
    },
    [`POST ${AT}/daily/start`]: () => { day = DAILY.offered; return DAILY.started },
    [`POST ${AT}/daily/carry`]: ({ body }: Asked) => {
      day = DAILY.answered
      if ((body as { leave?: boolean }).leave) return DAILY.left
      put(`${log.text}${NEW}\n`)
      return { ...DAILY.carried, edit: log.edit }
    },
    [`POST ${AT}/changes/${CARRIED}/undo`]: () => { put(log.text.replace(`${NEW}\n`, '')); day = DAILY.offered; return DAILY.undone },
    ...more,
  }
}
const editor = (page: ShownPage): EditorView => {
  const view = EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  if (!view) throw new Error(`no editor: ${page.text}`)
  return view
}
const textOf = (page: ShownPage) => editor(page).state.doc.toString()
async function written(page: ShownPage): Promise<ShownPage> {
  await vi.waitFor(async () => { await settled(); editor(page) }, { timeout: 5000 })
  return page
}
const show = async (first?: Day, more?: Answers, at = 'daily') => await written(await open(`/l/acme/${at}`, served(first, more)))
async function type(page: ShownPage, text: string): Promise<void> {
  editor(page).dispatch({ changes: { from: editor(page).state.doc.length, insert: text }, userEvent: 'input.type' })
  await settled()
}
/** Press a button's own key while it has the focus: the text has that as the page opens. */
async function pressAt(page: ShownPage, says: string, keys: string): Promise<void> {
  page.the('.carry button', says).focus()
  await page.press(keys)
}
const posted = (page: ShownPage, what: string) => page.of(what, 'POST').map(({ body }) => body)
const tick = (page: ShownPage, line: string) => page.click(page.the('.carry label', line).querySelector('input') as HTMLElement)

afterEach(async () => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
  expect(keepers.size).toBe(0)
})

it('opens at today’s log, and making none is no change', async () => {
  const page = await show()
  expect(page.all('h1')[0]?.textContent).toBe('Monday 14 December 2026')
  expect(page.the('.days', 'December').textContent?.replace(/\s+/g, ' ')).toContain('Mon 7, no log')
  expect(page.all('.days a').map((a) => [a.textContent, a.getAttribute('href'), a.getAttribute('aria-current')])).toEqual([
    ['Fri 11', '/l/acme/daily/2026-12-11', null], ['Mon 14, today', '/l/acme/daily', 'date'],
  ])
  expect(textOf(page)).toBe('## Plan\n')
  expect(page.the('.day-head', 'Kind').textContent).toMatch(/Kind daily log.*Level acme.*Version 1/)
  expect(page.the('aside .card', 'Linked from').textContent).toContain('raw')
  expect(page.the('aside', 'Today').textContent).toContain('Reply about <b>retention</b>')
  expect(page.the('aside', 'Today').textContent).toContain('Nothing is running.')
  expect(page.asked.filter(({ method, path }) => method === 'POST' && !path.endsWith('/visit'))).toEqual([])
  expect(document.title).toBe('Daily log, Mon 14 Dec · acme · toft')
})

it('says that today has no log yet, starts it with the cursor in its text, and takes that back', async () => {
  const page = await open('/l/acme/daily', served(DAILY.before, { [`POST ${AT}/changes/${STARTED}/undo`]: () => { day = { ...DAILY.offered, status: 'trashed' }; return REAL.documents.deleted } }))
  expect(page.text).toContain('No log for today yet')
  expect(page.text).toContain('offers the unticked lines of your last log, Fri 11 Dec')
  await page.press('Alt+N')
  await written(page)
  expect(posted(page, '/daily/start')).toEqual([{}])
  await vi.waitFor(async () => { await settled(); expect(document.activeElement?.className).toBe('editor') }, { timeout: 5000 })
  await page.click(page.button('Undo'))
  expect(posted(page, `${STARTED}/undo`)).toEqual([{}])
  expect(page.text).toContain('Today’s log is in the trash')
})

it('asks for a log to be taken back after what was typed in it, and keeps it when the console says that it was written in', async () => {
  const since = refused(409, 'CHANGED_SINCE', "it can't be undone any more: its text was changed since", 'Look at it.', { over: true })
  const page = await open('/l/acme/daily', served(DAILY.before, { [`POST ${AT}/changes/${STARTED}/undo`]: since }))
  await page.press('Alt+N')
  await written(page)
  await type(page, 'Typed\n')
  await page.press('Alt+Z')
  const sent = page.asked.filter(({ method, path }) => method === 'POST' && (path.includes(`/documents/${ID}/`) || path.includes('/changes/')))
  expect(sent.map(({ path }) => path.split('/').at(-1))).toEqual(['draft', 'undo'])
  expect([log.text, textOf(page)]).toEqual(['## Plan\nTyped\n', '## Plan\nTyped\n'])
  expect(page.text).toContain("Not undone: Started today’s log from the daily log template (docs.daily). It can't be undone any more: its text was changed since.")
})

it('says once that the console does not answer', async () => {
  const page = await show()
  const gone = () => refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.')
  for (const path of [`${AT}/daily/2026-12-14`, `${AT}/documents/${ID}`]) page.answers[path] = gone
  await later(30_000)
  expect(page.all('main .error')).toHaveLength(1)
  expect(textOf(page)).toBe('## Plan\n')
})

it('offers the unticked lines of the last log, and carries over only those that stay picked', async () => {
  const page = await show()
  const box = page.the('section', 'Lines to carry over')
  expect(box.textContent).toContain('3 unticked lines in your last log, Fri 11 Dec')
  expect([...box.querySelectorAll('label')].map((one) => [one.textContent?.trim(), one.className, one.querySelector('input')?.checked])).toEqual([
    ['Draft the <b>grants</b>', '', true], ['for ORDERS', 'under', true], ['Ask Ana', '', true],
  ])
  expect(posted(page, '/daily/carry')).toEqual([])
  await tick(page, 'for ORDERS')
  await tick(page, 'Ask Ana')
  await pressAt(page, 'Carry over', 'Alt+C')
  expect(posted(page, '/daily/carry')).toEqual([{ lines: [3], of: DAILY.offered.offer?.of }])
  expect(textOf(page)).toBe(`## Plan\n${NEW}\n`)
  expect(page.the('.notice', 'Carried').textContent).toContain('Carried 2 lines over into today’s log. The log of Fri 11 Dec stays as it is')
  expect(focused()).toContain('Look again') // the button that was pressed is gone
  // the next look at the document finds its new text: that is no news, and Undo stays
  await later(6000 - 1)
  expect(page.text).not.toContain('changed elsewhere')
})

it('takes them out again with Undo, and offers them again', async () => {
  const page = await show()
  await page.press('Alt+C')
  await type(page, 'Typed since\n')
  await later(3000)
  await page.press('Alt+Z')
  expect(posted(page, `${DAILY.carried.undo}/undo`)).toEqual([{}])
  expect(textOf(page)).toBe('## Plan\nTyped since\n')
  expect(page.all('.carry label')).toHaveLength(3)
  expect(page.the('.day-head', '').textContent).not.toContain('elsewhere')
})

it('says which lines an undo leaves there', async () => {
  const page = await show(undefined, { [`POST ${AT}/changes/${CARRIED}/undo`]: { ...DAILY.undone, removed: 1, stay: 1, note: '1 of the lines stays: changed since' } })
  await page.press('Alt+C')
  await page.press('Alt+Z')
  expect(page.the('.notice', 'Undone').textContent).toContain('1 of the lines stays: changed since')
})

it('says that another call was first', async () => {
  const page = await show(undefined, { [`POST ${AT}/daily/carry`]: () => { day = DAILY.answered; return { ...DAILY.carried, carried: 0, undo: undefined, lines: [], note: '2 of them went into today\'s log just now, by another call' } } })
  await page.press('Alt+C')
  const said = page.the('.notice', 'Nothing was carried over').textContent
  expect(said).toContain('just now, by another call')
  expect(said).not.toContain('Undo')
})

describe('the focus goes on', () => {
  it('in the box that an undo brings back', async () => {
    const page = await show()
    await pressAt(page, 'Carry over', 'Alt+C')
    expect(focused()).toContain('Look again')
    await page.press('Alt+Z')
    expect(page.all('.carry')).toHaveLength(1)
    expect(focused()).toContain('Carry over')
  })
  it('also from the Undo that was pressed', async () => {
    const page = await show()
    await pressAt(page, 'Carry over', 'Alt+C')
    const undo = page.the('.notice button', 'Undo') as HTMLElement
    undo.focus()
    await page.click(undo)
    expect(page.all('.carry')).toHaveLength(1)
    expect(focused()).toContain('Carry over')
  })
  it('in the text that had it before Undo was pressed', async () => {
    const page = await show(undefined, { [`POST ${AT}/daily/carry`]: () => { day = { ...DAILY.answered, offer: null }; return { ...DAILY.carried, edit: log.edit } } })
    await page.press('Alt+C')
    expect(document.activeElement?.className).toBe('editor') // nothing is left to look at
    const undo = page.the('.notice button', 'Undo') as HTMLElement
    undo.focus()
    // a browser names the box around the editor, which takes no focus itself
    undo.dispatchEvent(new FocusEvent('focusin', { bubbles: true, relatedTarget: page.all('.editor')[0] }))
    await page.click(undo)
    expect(page.all('.carry')).toHaveLength(1)
    expect(document.activeElement?.shadowRoot?.activeElement?.className).toContain('cm-content')
  })
  it('in the text, when the offer goes as its lines were answered elsewhere', async () => {
    const page = await show()
    ;(page.button('Carry over') as HTMLElement).focus()
    day = { ...DAILY.answered, offer: null }
    await later(11_000)
    expect(page.all('.carry')).toEqual([])
    expect(document.activeElement?.closest('.editor')).toBeTruthy()
  })
})

it('closes the box again when a part of the rest was carried over', async () => {
  const page = await show(DAILY.answered)
  await page.press('Alt+L')
  expect(page.all('.carry label')).toHaveLength(1)
  await page.press('Alt+C')
  expect(posted(page, '/daily/carry')).toHaveLength(1)
  expect(page.all('.carry')).toEqual([]) // though the last log has another one still
  expect(page.button('Look again')).toBeTruthy()
})

it('carries nothing over while two texts are apart', async () => {
  const stale = refused(409, 'DRAFT_STALE', 'its text was changed since', 'Say which goes on.')
  const page = await show(undefined, {
    [`POST ${AT}/documents/${ID}/draft`]: () => { log = { ...log, text: 'Theirs\n', edit: 7 }; return stale },
    [`POST ${AT}/documents/${ID}/aside`]: { mine: 2, theirs: 3 },
  })
  await type(page, 'Mine\n')
  await later(3000)
  expect(page.button('Carry over').textContent).toContain('Say first which of the two texts goes on')
  await page.press('Alt+C')
  expect(posted(page, '/daily/carry')).toEqual([])
})

it('shows what a line hides', async () => {
  const { offer } = DAILY.offered
  const page = await show({ ...DAILY.offered, offer: offer && { ...offer, lines: [{ line: 3, text: 'Pay \u202eten', under: null, times: 1, key: 'a' }] } })
  const said = page.all('.carry label')[0]?.textContent ?? ''
  expect(said).toContain('Pay ')
  expect(said).not.toContain('\u202e')
})

it('says of a log that was started elsewhere meanwhile what it is, with no Undo of it', async () => {
  const page = await open('/l/acme/daily', served(DAILY.before, { [`POST ${AT}/daily/start`]: () => { day = DAILY.offered; return { ...DAILY.started, made: false } } }))
  await page.press('Alt+N')
  await written(page)
  expect(page.the('.notice', 'started elsewhere').textContent).not.toContain('Undo')
})

it('leads on from the text of a log that goes to the trash elsewhere', async () => {
  const page = await show()
  editor(page).focus()
  day = { ...DAILY.offered, status: 'trashed', offer: null }
  await later(11_000)
  expect(page.text).toContain('Today’s log is in the trash')
  expect(focused()).toContain('Previous')
})

it('asks for its links again with each version', async () => {
  const page = await show()
  const asked = () => page.of(`/artifacts/${ID}`, 'GET').length
  const before = asked()
  await type(page, '[[Orders]]\n')
  await page.press('Ctrl+S')
  await settled()
  expect(posted(page, `${ID}/save`)).toHaveLength(1)
  expect(asked()).toBe(before + 1)
})

it('lists the tasks that are due as the board does', async () => {
  const [task] = REAL.due.tasks as Task[]
  const tasks = [{ due: '2026-12-14' }, { due: '2026-12-01', priority: 'low' }, { due: '2026-12-01', priority: 'high' }]
    .map((one, n) => ({ ...task, ...one, id: `01K0000000000000000000009${n}`, title: `Task ${n}` }))
  const page = await show(undefined, { [`${AT}/daily/due`]: { ...REAL.due, tasks, total: 3 } })
  expect(page.all('aside a').map((one) => one.textContent).filter((one) => one?.startsWith('Task'))).toEqual(['Task 2', 'Task 1', 'Task 0'])
})

it('leads to the others at the head of Tasks, whether they are late, due today or to chase', async () => {
  const page = await show(undefined, { [`${AT}/daily/due`]: { ...REAL.due, total: 5 } })
  expect(page.link('And 4 more').getAttribute('href')).toBe('/l/acme/tasks')
  expect(page.the('aside .due-today', '').textContent).toBe('to chase since Tue 1 Dec')
})

it('keeps what was typed as the page is left, and nothing goes on after that', async () => {
  const page = await show()
  await type(page, 'Typed\n')
  await page.press('Alt+P')
  await written(page)
  await later(100)
  expect(log.text).toBe('## Plan\nTyped\n')
  expect([...keepers].map((one) => one.id)).not.toContain(ID)
})

it('sends what was typed before the lines go into it', async () => {
  const page = await show()
  await type(page, 'Typed\n')
  await page.press('Alt+C')
  expect(page.asked.filter(({ method, path }) => method === 'POST' && /draft|carry/.test(path)).map(({ path }) => path.split('/').at(-1))).toEqual(['draft', 'carry'])
  expect(textOf(page)).toBe(`## Plan\nTyped\n${NEW}\n`)
  // the text that comes from the server is the page's own change
  expect(page.the('.notice', 'Carried').textContent).toContain('Undo')
  expect(page.the('.day-head', '').textContent).not.toContain('elsewhere')
})

it('what is typed while the lines go into the log gets them too, and Undo stays', async () => {
  let answer: (() => void) | undefined
  const page = await show(undefined, { [`POST ${AT}/daily/carry`]: () => new Promise((done) => {
    answer = () => {
      log = { ...log, text: `## Plan\n${NEW}\n`, edit: 2, latest: 2 }
      day = DAILY.answered
      done({ ...DAILY.carried, edit: 2 })
    }
  }) })
  await page.press('Alt+C')
  await type(page, 'Typed\n')
  page.answers[`POST ${AT}/documents/${ID}/draft`] = ({ body }: Asked) => {
    expect(body).toMatchObject({ base: 1, text: '## Plan\nTyped\n' })
    log = { ...log, text: `## Plan\n${NEW}\nTyped\n`, edit: 3, draft: true }
    return { kept: true, edit: 3, draft: true, draft_at: null, latest: 2, text: log.text, renamed: false }
  }
  answer?.()
  await settled()
  expect(textOf(page)).toBe('## Plan\nTyped\n')
  await later(3000)
  expect(textOf(page)).toBe(`## Plan\n${NEW}\nTyped\n`)
  expect(page.the('.notice', 'Carried').textContent).toContain('Undo')
  expect(page.all('.unkept')).toEqual([])
})

describe('a change of the lines elsewhere, that comes into what is typed here', () => {
  /** The next draft is answered with a line in it that was not in what was sent. */
  const brings = (page: ShownPage, edit: number) => {
    page.answers[`POST ${AT}/documents/${ID}/draft`] = ({ body }: Asked) => {
      log = { ...log, text: `- [ ] Ask Ana\n${(body as { text: string }).text}`, edit, draft: true }
      return { kept: true, edit, draft: true, draft_at: null, latest: 2, text: log.text, renamed: false }
    }
  }
  it('is told', async () => {
    const page = await show()
    brings(page, 3)
    await type(page, 'Typed\n')
    await later(3000)
    expect(textOf(page)).toContain('Ask Ana')
    expect(page.the('.notice', 'elsewhere').textContent).toContain('A line was carried over into this text, taken out of it or ticked, or a name in it was made a link, elsewhere')
  })
  it('is told after lines were carried over here too', async () => {
    const page = await show()
    await page.press('Alt+C') // edit 2
    brings(page, 4)
    await type(page, 'Typed\n')
    await later(3000)
    expect(page.the('.notice', 'elsewhere').textContent).toContain('A line was carried over')
  })
  it('and one made here is not: its notice, with Undo or of it, stays', async () => {
    const page = await show(undefined, { [`POST ${AT}/changes/${CARRIED}/undo`]: () => { log = { ...log, edit: 3 }; return { ...DAILY.undone, edit: 3 } } })
    await page.press('Alt+C')
    await type(page, 'Typed\n')
    brings(page, 4)
    await page.press('Alt+Z')
    await later(3000)
    expect(textOf(page)).toContain('Ask Ana')
    expect(page.the('.notice', '').textContent).toContain('Undone')
  })
})

it('a second press carries nothing over twice', async () => {
  let answer: (() => void) | undefined
  const page = await show(undefined, { [`POST ${AT}/daily/carry`]: () => new Promise((done) => { answer = () => done(DAILY.carried) }) })
  await page.press('Alt+C')
  await page.press('Alt+C')
  await page.press('Alt+L')
  expect(posted(page, '/daily/carry')).toHaveLength(1)
  answer?.()
  await settled()
  expect(posted(page, '/daily/carry')).toHaveLength(1)
})

it('says how many more there are than it lists', async () => {
  const { offer } = DAILY.offered
  const page = await show({ ...DAILY.offered, offer: offer && { ...offer, more: 40 } })
  expect(page.the('.carry', '').textContent).toContain('43 unticked lines in your last log')
  expect(page.text).toContain('The other 40 are not listed: once these went over, Look again lists them.')
})

describe('lines that say the same', () => {
  const twins = () => {
    const { offer } = DAILY.offered
    const line = { text: 'Follow up', under: null, times: 1 }
    return { ...DAILY.offered, offer: offer && { ...offer, lines: [{ ...line, line: 3, key: 'a' }, { ...line, line: 5, key: 'b' }, { ...line, line: 9, text: 'Read', key: 'c', times: 2 }] } }
  }
  const boxes = (page: ShownPage) => page.all<HTMLInputElement>('.carry input').map((one) => one.checked)
  it('are told apart by where they are, and picked one by one', async () => {
    const page = await show(twins())
    expect(page.all('.carry label').map((one) => one.textContent?.trim())).toEqual(['Follow up line 3', 'Follow up line 5', 'Read 2 times'])
    await page.click(page.all('.carry input')[0] as HTMLElement)
    expect(boxes(page)).toEqual([false, true, true])
    await page.press('Alt+C')
    expect(posted(page, '/daily/carry')).toEqual([{ lines: [5, 9], of: DAILY.offered.offer?.of }])
  })
  it('stay as they were picked when their log changes before them', async () => {
    const page = await show(twins())
    await page.click(page.all('.carry input')[0] as HTMLElement)
    const { offer } = twins()
    day = { ...DAILY.offered, offer: offer && { ...offer, of: `${FRIDAY}:9`, lines: [{ text: 'Follow up', under: null, times: 1, line: 1, key: 'new' }, ...offer.lines.map((one) => ({ ...one, line: one.line + 2 }))] } }
    await later(11_000)
    expect(boxes(page)).toEqual([true, false, true, true])
  })
})

it('needs a line to carry over', async () => {
  const page = await show()
  for (const line of ['Draft', 'for ORDERS', 'Ask Ana']) await tick(page, line)
  expect(page.button('Carry over').textContent).toContain('Tick a line first')
  await page.press('Alt+C')
  expect(posted(page, '/daily/carry')).toEqual([])
})

it('leaves them, and shows them again when asked', async () => {
  const page = await show()
  await pressAt(page, 'Leave', 'Alt+L')
  expect(posted(page, '/daily/carry')).toEqual([{ leave: true, of: DAILY.offered.offer?.of }]) // no other day's, just after midnight
  expect(page.text).toContain('nothing was carried over')
  expect(page.all('.carry')).toEqual([])
  expect(page.text).toContain('1 unticked line of the log of Fri 11 Dec was left there.')
  expect(focused()).toContain('Look again')
  await later(500)
  await page.press('Alt+L')
  expect(page.all('.carry label')).toHaveLength(1)
  await page.press('Alt+L')
  expect(page.all('.carry')).toEqual([])
  expect(posted(page, '/daily/carry')).toHaveLength(1)
})

it('says why they were not carried over, and what there is now', async () => {
  const page = await show(undefined, { [`POST ${AT}/daily/carry`]: () => { day = DAILY.answered; day = { ...day, offer: day.offer && { ...day.offer, answered: false } }; return refused(409, 'OFFER_CHANGED', 'the lines were changed since', 'List them.') } })
  await tick(page, 'Ask Ana')
  await page.press('Alt+C')
  expect(page.the('.notice', 'changed since').textContent).toContain('List them.')
  expect(page.all<HTMLInputElement>('.carry input').map((one) => one.checked)).toEqual([false]) // Ana, as it was
  expect(textOf(page)).toBe('## Plan\n')
})

it('steps to the days that have a log', async () => {
  const page = await show()
  expect(page.button('Next').textContent).toContain('Tomorrow’s log opens tomorrow, from the template')
  await page.press('Alt+P')
  await written(page)
  expect(window.location.pathname).toBe('/l/acme/daily/2026-12-11')
  expect(page.all('h1')[0]?.textContent).toBe('Friday 11 December 2026')
  expect(page.button('Previous').textContent).toContain('No earlier day has a log')
  expect([page.text.includes('Tasks due'), page.text.includes('Linked from this log')]).toEqual([false, true])
  expect(page.all('.carry')).toEqual([])
  await page.press('Alt+F')
  expect(window.location.pathname).toBe('/l/acme/daily')
})

it('a day without a log says so, and one to come', async () => {
  const none = { ...DAILY.earlier, id: null, title: null, status: null, day: '2026-12-12', previous: '2026-12-11' }
  const page = await open('/l/acme/daily/2026-12-12', served(undefined, { [`${AT}/daily/2026-12-12`]: none }))
  expect(page.text).toContain('No log on that day')
  expect(page.the('.days .shown', 'Sat 12').textContent).toBe('Sat 12, no log')
  expect(page.all('button').some((one) => one.textContent?.includes('Start'))).toBe(false)
  close()
  const ahead = await open('/l/acme/daily/2027-01-02', served(undefined, { [`${AT}/daily/2027-01-02`]: { ...none, day: '2027-01-02' } }))
  expect(ahead.text).toContain('That day is still to come')
})

it('stays at its day over midnight, and leads to the new one', async () => {
  const page = await show()
  await type(page, 'Late\n')
  day = { ...DAILY.before, today: '2026-12-15', day: '2026-12-15', previous: '2026-12-14' }
  page.answers[`${AT}/daily/2026-12-14`] = { ...DAILY.answered, today: '2026-12-15', offer: null }
  await later(11_000)
  expect(page.of('/daily/2026-12-14').length).toBeGreaterThan(0)
  expect(textOf(page)).toBe('## Plan\nLate\n')
  expect(page.text).toContain('A new day began while this page was open: today is Tuesday 15 December 2026.')
  await page.press('Alt+O')
  expect(page.all('h1')[0]?.textContent).toBe('Tuesday 15 December 2026')
  expect(page.text).toContain('No log for today yet')
  await later(3000)
  expect(log.text).toBe('## Plan\nLate\n')
})

it('a log in the trash is restored, or another one is started', async () => {
  const gone = { ...DAILY.offered, status: 'trashed', restore_by: '2027-01-13T14:00:00.000+00:00', offer: null }
  const page = await open('/l/acme/daily', served(gone, { [`POST ${AT}/documents/${ID}/restore`]: () => { day = DAILY.offered; return {} } }))
  expect(page.text).toContain('It can be restored until')
  await page.press('Alt+W')
  await written(page)
  expect(posted(page, `${ID}/restore`)).toEqual([{}])
  close()
  const other = await open('/l/acme/daily', served(gone))
  await other.press('Alt+N')
  await written(other)
  expect(posted(other, '/daily/start')).toEqual([{}])
})

it('takes no change on an archived tenant, whose logs can still be read', async () => {
  const start = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
  const page = await show({ ...DAILY.offered, read_only: true }, { '/api/start': start })
  expect(page.all('.carry')).toEqual([])
  expect(editor(page).state.readOnly).toBe(true)
  close()
  const none = await open('/l/acme/daily', served(DAILY.before, { '/api/start': start }))
  expect(none.button('Start today’s log').textContent).toContain('acme is archived')
  await none.press('Alt+N')
  expect(posted(none, '/daily/start')).toEqual([])
})

it('says of each running job when it began, and for how long it goes on', async () => {
  const page = await show(undefined, { [`${AT}/runs`]: { runs: [{ ...REAL.run.running, started_at: '2026-12-22T11:53:00Z' }] } })
  const said = () => page.the('aside', 'Running jobs').textContent
  expect(said()).toMatch(/echo\.register\s*began (today|yesterday) \d\d:\d\d, for 3h07m/)
  await later(60_000)
  expect(said()).toContain(', for 3h08m')
})

it('says why a day can’t be shown, and leads to today', async () => {
  const page = await open('/l/acme/daily/someday', served(undefined, { [`${AT}/daily/someday`]: refused(400, 'INVALID_PARAMS', '`day` is no day', 'Type one.') }))
  expect(page.text).toContain('`day` is no day')
  await page.press('Alt+O')
  await written(page)
  expect(window.location.pathname).toBe('/l/acme/daily')
})

it('tells Global only whether each level has started its log', async () => {
  const page = await open('/global/daily', { '/api/levels/acme/daily': DAILY.offered, '/api/levels/borealis/daily': { ...DAILY.offered, status: 'trashed' } })
  expect(page.the('main a', 'acme').textContent).toContain('today’s log is started')
  expect(page.the('main a', 'borealis').textContent).toContain('no log for today yet')
  expect(page.the('main a', 'Personal').getAttribute('href')).toBe('/l/personal/daily')
  expect(page.shown).not.toContain('grants')
})

describe('a line of its checklist that becomes a task', () => {
  const LINE = '- [ ] Ask the DBA'
  const LINK = ' [[task:Ask the DBA|task]]'
  const makes = ({ body }: Asked) => {
    const { says } = body as { says: string }
    const was = log.text
    const has = (text: string) => { log = { ...log, text, edit: log.edit + 1, latest: log.latest + 1 } }
    has(was.replace(says, `${says}${LINK}`))
    return { ...REAL.in_text.task_made, task_title: 'Ask the DBA', due: null, edit: log.edit, ...undoneBy(() => { has(was); return {} }) }
  }
  const press = (page: ShownPage, how: KeyboardEventInit) => { editor(page).contentDOM.dispatchEvent(new KeyboardEvent('keydown', { ctrlKey: true, bubbles: true, cancelable: true, ...how })) }
  /** Its key is pressed in the line that was typed last. */
  async function asked(more: Answers = {}): Promise<ShownPage> {
    const page = await show(DAILY.offered, { [`POST ${AT}/documents/${ID}/make_task`]: makes, ...more })
    await type(page, LINE)
    editor(page).dispatch({ selection: { anchor: editor(page).state.doc.length } })
    expect(posted(page, 'make_task')).toEqual([])
    press(page, { key: '>', keyCode: 190, shiftKey: true })
    await settled()
    return page
  }

  it('is made when its key says so, and an Undo takes both back', async () => {
    const page = await asked()
    expect(posted(page, 'make_task')).toEqual([{ line: 2, says: LINE }])
    expect(textOf(page)).toBe(`## Plan\n${LINE}${LINK}`)
    expect(page.text).toContain('Made the task “Ask the DBA” (docs.make_task).')
    expect(page.text).not.toContain('was changed elsewhere')
    await page.press('Alt+Z')
    expect(textOf(page)).toBe(`## Plan\n${LINE}`)
  })

  it('goes back by Ctrl+Z straight after, and no word that was typed before', async () => {
    const page = await asked()
    press(page, { key: 'z', keyCode: 90 })
    await settled()
    expect(page.asked.filter(({ path }) => /\/undo$/.test(path))).toHaveLength(1)
    expect(textOf(page)).toBe(`## Plan\n${LINE}`)
  })

  it('is no news from elsewhere when the line is typed on meanwhile', async () => {
    let answered = () => {}
    const page = await asked({
      [`POST ${AT}/documents/${ID}/make_task`]: async (one: Asked) => { await new Promise<void>((done) => { answered = done }); return makes(one) },
      [`POST ${AT}/documents/${ID}/draft`]: ({ body }: Asked) => { // as `docs.draft` does: the link goes behind the line as it is by now
        const { text } = body as { text: string }
        const isMade = log.text.includes(LINK)
        log = { ...log, text: isMade && !text.includes(LINK) ? `${text}${LINK}` : text, edit: log.edit + 1, draft: true }
        return { ...REAL.documents.drafted, edit: log.edit, draft: true, draft_at: null, latest: log.latest, ...(log.text === text ? {} : { text: log.text }) }
      },
    })
    await type(page, ' and Bo')
    answered()
    await vi.waitFor(async () => { await later(500); expect(textOf(page)).toBe(`## Plan\n${LINE} and Bo${LINK}`) }, { timeout: 5000 })
    expect(page.text).toContain('Made the task “Ask the DBA”')
    expect(page.text).not.toContain('elsewhere')
  })
})
