// The Inbox (`screens/inbox/InboxPage.vue`): what waits in a level is walked by keyboard, filed as it is
// suggested or as its reader picks, or deleted, one by one or several at once, each with its Undo.
import { afterEach, describe, expect, it } from 'vitest'
import { notice } from '../src/notices'
import type { Capture, Sorted } from '../src/screens/inbox/shapes'
import { a, deleted, filed, would } from '../src/screens/inbox/sorting'
import { REAL } from './answers'
import { type Answers, type Asked, close, later, level, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(close)
const INBOX = '/api/levels/acme/inbox'
const capture = (id: string, more: Partial<Capture> = {}): Capture => ({
  id, name: `Thought ${id}`, type: 'document', kind: 'note', status: null, captured: '2026-12-22T01:00:00.000+00:00', due: null, tags: '', suggested: null, initiative: null, initiative_id: null, why: null, ...more,
})
const SOME = [
  capture('A', { name: 'Load failed', suggested: 'problem', why: 'it says that something failed' }),
  capture('B', { name: 'Call Anna fri about the DWH Exit', suggested: 'task', why: 'it ends in a day or a priority', initiative: 'DWH Exit', initiative_id: 'I1' }),
  capture('C'), capture('D', { type: 'task', kind: 'task', due: '2026-12-24', tags: 'oracle, dwh', suggested: 'task', why: 'it is a task' }),
]
interface Body { captures: string[]; as_?: string; suggested?: boolean; dry_run?: boolean }
/** A server that keeps what waits: what is filed or deleted is gone the next time it is asked, and an Undo
 * brings it back. */
function server(captures: readonly Capture[] = SOME): Answers {
  let now = [...captures]
  const did = (body: Body, become: (one: Capture) => string | null) => {
    const before = now
    const those = body.captures.map((id) => {
      const one = now.find((each) => each.id === id)
      const to = one ? become(one) : null
      return { id, name: one?.name ?? '', was: one?.kind ?? '', now: to, initiative: null, changes: !!to, why: to ? null : 'nothing is suggested for it' }
    })
    const done = those.filter((each) => each.changes)
    const said: Sorted = { changed: done.length, left: those.length - done.length, dry_run: !!body.dry_run, captures: those }
    if (body.dry_run) return said
    now = now.filter(({ id }) => !done.some((each) => each.id === id))
    return { ...said, ...undoneBy(() => { now = before; return {} }) }
  }
  return {
    [INBOX]: () => ({ captures: now, waiting: now.length, kinds: ['note', 'idea', 'problem', 'reference'] }),
    [`POST ${INBOX}/sort`]: ({ body }: Asked) => did(body as Body, (one) => (body as Body).as_ ?? ((body as Body).suggested ? one.suggested : one.kind)),
    [`POST ${INBOX}/delete`]: ({ body }: Asked) => did(body as Body, (one) => (one.type === 'task' ? 'dropped' : 'trash')),
  }
}
const show = (answers: Answers = server(), address = '/l/acme/inbox') => open(address, answers)
const names = (page: ShownPage) => page.all('.captures a').map((one) => one.textContent)
const at = (page: ShownPage) => page.all('.captures [aria-current] a').map((one) => one.textContent).join()
const card = (page: ShownPage) => page.all('.sort-card')[0]?.textContent?.replace(/\s+/g, ' ') ?? ''
const sent = (page: ShownPage, what = 'sort') => page.of(`/inbox/${what}`, 'POST').map(({ body }) => body)
const picked = (page: ShownPage) => (page.all('.sort-card .choice:has(input:checked)')[0]?.textContent ?? '').trim()
const isOn = (name: string) => document.activeElement?.textContent === name
const rest = () => later(450) // after which another change can be made

describe('the list', () => {
  it('has what waits in the level, what it is, and what it may be filed as', async () => {
    const page = await show()
    expect(names(page)).toEqual(SOME.map(({ name }) => name))
    expect(page.text).toContain('4 unsorted captures in acme.')
    const [first, second, third, fourth] = page.all('.captures > li').map((one) => one.textContent?.replace(/\s+/g, ' '))
    expect(first).toContain('Suggested: a problem')
    expect(second).toContain('Suggested: a task, in DWH Exit')
    expect(third).toContain('No suggestion')
    expect(fourth).toContain('due Thu 24 Dec · #oracle · #dwh')
    expect(fourth).toContain('Suggested: keep it a task')
    expect(page.all('.captures a').map((one) => one.getAttribute('href'))).toEqual(['/l/acme/documents/A', '/l/acme/documents/B', '/l/acme/documents/C', '/l/acme/tasks/D'])
  })
  it('begins at the first one, and the arrows walk it', async () => {
    const page = await show()
    expect([isOn('Load failed'), at(page)]).toEqual([true, 'Load failed'])
    await page.press('ArrowDown')
    expect([isOn(SOME[1]?.name ?? ''), at(page)]).toEqual([true, SOME[1]?.name])
    expect(card(page)).toContain('2 of 4')
    expect(card(page)).toContain('Files it as a task in Tasks, in DWH Exit.')
  })
  it('says how to begin when nothing waits, and opens the box from there', async () => {
    const page = await show(server([]))
    expect(page.text).toContain('The inbox of acme is empty')
    await page.click(page.button('Capture something'))
    expect(page.all('dialog.capture-box').map((one) => one.textContent)).toEqual([expect.stringContaining('Quick capture to acme’s Inbox')])
  })
  it('is narrowed by a kind and by words, and one that is hidden is not filed', async () => {
    const page = await show()
    await page.type('Find a capture', 'anna')
    expect([names(page), at(page)]).toEqual([[SOME[1]?.name], SOME[1]?.name])
    await page.press('Alt+X')
    expect(names(page)).toHaveLength(4)
    await page.click(page.the('.inbox .chips .choice', 'task1'))
    expect(names(page)).toEqual(['Thought D'])
  })
  it('says of more than it shows how many there are', async () => {
    const page = await show({ [INBOX]: { captures: SOME, waiting: 731, kinds: [] } })
    expect(page.text).toContain('These are the last 4 captures of 731.')
  })
})

describe('one of them', () => {
  it('is filed as it is suggested by one key, which goes to the next, and Ctrl+Z brings it back', async () => {
    const page = await show()
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['A'], as_: 'problem' }])
    expect(notice.value?.text).toBe('Filed as a problem: Load failed (inbox.sort)')
    expect([names(page).length, at(page), isOn(SOME[1]?.name ?? '')]).toEqual([3, SOME[1]?.name, true])
    await page.press('ArrowDown')
    await page.press('Ctrl+Z') // to put it right: its reader is at it again
    expect([names(page).length, at(page), isOn('Load failed')]).toEqual([4, 'Load failed', true])
  })
  it('one press files one: the second of two quick ones, and a key that is held, do nothing', async () => {
    const page = await show()
    await page.press('Alt+S')
    await page.press('Alt+S')
    expect(sent(page)).toHaveLength(1)
    await rest()
    await page.press('Alt+S')
    expect(sent(page)[1]).toEqual({ captures: ['B'], as_: 'task', initiative: 'I1' })
  })
  it('is filed as another kind, picked with the arrows; then the list has the focus again', async () => {
    const page = await show()
    await page.press('Alt+K')
    expect([picked(page), (document.activeElement as HTMLInputElement).value]).toEqual(['problem', 'problem'])
    await page.click(page.the('.sort-card .choice', 'idea'))
    ;(document.activeElement as HTMLElement).closest('.sort-card')?.querySelector<HTMLElement>('input:checked')?.focus()
    expect(card(page)).toContain('Files it as an idea in the knowledge base.')
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['A'], as_: 'idea' }])
    expect([isOn(SOME[1]?.name ?? ''), picked(page)]).toEqual([true, 'task']) // its own, not that of the one before
  })
  it('keeps what was picked for it while its reader looks at another', async () => {
    const page = await show()
    await page.click(page.the('.sort-card .choice', 'idea'))
    await page.click(page.all('.captures > li')[2] as HTMLElement)
    expect([at(page), picked(page)]).toEqual(['Thought C', 'note'])
    await page.click(page.all('.captures > li')[0] as HTMLElement)
    expect(picked(page)).toBe('idea')
  })
  it('is skipped by a key, and after the last comes the first', async () => {
    const page = await show()
    const seen = []
    for (let n = 0; n < 4; n += 1) { await page.press('Alt+F'); seen.push(at(page)) }
    expect(seen).toEqual([SOME[1]?.name, 'Thought C', 'Thought D', 'Load failed'])
    expect([isOn('Load failed'), sent(page)]).toEqual([true, []])
  })
  it('is deleted by Del on its row, and not while a word is looked for', async () => {
    const page = await show()
    await page.press('Delete')
    expect(sent(page, 'delete')).toEqual([{ captures: ['A'] }])
    expect(notice.value?.text).toBe('Moved to the trash: Load failed (inbox.delete)')
    await rest()
    await page.press('Alt+Q')
    await page.press('Delete')
    expect(sent(page, 'delete')).toHaveLength(1)
  })
  it('that is a task or a file stays one, and its page changes it', async () => {
    const page = await show()
    await page.press('End')
    expect(card(page)).toContain('A task stays a task')
    expect(page.all('.sort-card .choice')).toEqual([])
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['D'], as_: 'task' }])
  })
  it('leaves the initiative that was suggested, and takes another and a link', async () => {
    const [itself, other] = [{ id: 'B', name: 'Call Anna', type: 'document', read_only: false }, { id: 'I2', name: 'Oracle move', type: 'initiative', read_only: false }]
    const found = ({ query }: Asked) => ({ artifacts: query.type ? [other] : [itself, other] })
    const page = await show({ ...server(), '/api/levels/acme/artifacts': found })
    await page.press('ArrowDown')
    await page.click(page.the('.sort-card button', 'Not in DWH Exit'))
    expect(card(page)).toContain('Files it as a task in Tasks.')
    for (const key of ['Alt+N', 'Alt+L']) { // the capture itself is not among them
      await page.press(key)
      await page.press('Enter') // the one that is marked: what the field shows is picked
      expect(document.activeElement?.textContent).toContain(key.replace('+', '')) // back on the button that opened it
    }
    expect(card(page)).toContain('Files it as a task in Tasks, in Oracle move, linked to Oracle move.')
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['B'], as_: 'task', initiative: 'I2', about: 'I2' }])
    expect(page.of('/artifacts').map(({ query }) => query.type ?? '')).toEqual(['initiative', ''])
  })
  it('is not filed while a name is typed that is not picked: it says so, and files it once that is picked or left', async () => {
    const found = [{ id: 'I2', name: 'Oracle move', type: 'initiative', read_only: false }]
    const page = await show({ ...server(), '/api/levels/acme/artifacts': { artifacts: found }, '/api/levels/acme/search': ({ query }: Asked) => ({ artifacts: query.text === 'Ora' ? found : [] }) })
    for (const [key, what, said] of [['Alt+N', 'Part of its name', 'initiative'], ['Alt+L', 'What it is about', 'link']] as const) {
      await page.press(key)
      await page.fill(what, 'Orx')
      await later(200)
      await page.press('Alt+S')
      expect(sent(page)).toEqual([])
      expect(card(page)).toContain(`“Orx” is typed as the ${said}, and none is picked. Pick one, or Esc leaves it.`)
      await page.fill(what, '')
      expect(card(page)).not.toContain('is typed as')
      await page.fill(what, 'Orx')
      await page.press('Escape')
      expect(card(page)).not.toContain('is typed as')
    }
    await page.press('Alt+N')
    await page.fill('Part of its name', 'Ora')
    await later(200)
    await page.press('Enter')
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['A'], as_: 'problem', initiative: 'I2' }])
  })
  it.each([['a field of the card', 'Title', 'Alt+S'], ['the row', null, 'Delete']])('that was the last one, from %s, has the focus where the next begins', async (_from, field, key) => {
    const page = await show(server(SOME.slice(0, 1)))
    if (field) await page.fill(field, 'Mend it')
    await page.press(key)
    await settled()
    expect(page.text).toContain('The inbox of acme is empty')
    expect(document.activeElement).toBe(page.button('Capture something'))
  })
  it('that was the last one a filter shows has the focus in the filter', async () => {
    const page = await show()
    await page.type('Find a capture', 'anna')
    await page.fill('Tags', 'dwh')
    await page.press('Alt+S')
    await settled()
    expect(page.text).toContain('No capture matches these filters')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Find a capture')
  })
  it('that an Undo brings back is as it is suggested again, and no more what it was filed as', async () => {
    const page = await show()
    await page.click(page.the('.sort-card .choice', 'idea'))
    await page.press('Alt+S')
    expect(names(page)).not.toContain('Load failed')
    await page.click(page.button('Undo'))
    expect([at(page), picked(page)]).toEqual(['Load failed', 'problem'])
  })
  it('that is a task that is over says so, and Delete only takes it out of the Inbox', async () => {
    const page = await show({ ...server([capture('D', { type: 'task', kind: 'task', status: 'done' })]), [`POST ${INBOX}/delete`]: () => ({ changed: 1, left: 0, dry_run: false, captures: [{ id: 'D', name: 'Pay the bill', was: 'task', now: 'done', initiative: null, changes: true, why: null }], ...undoneBy() }) })
    expect(page.all('.captures > li')[0]?.textContent).toContain(' · done')
    expect(card(page)).toContain('This one is done: Delete only takes it out of the Inbox.')
    await page.press('Delete')
    expect(notice.value?.text).toBe('Out of the Inbox, and still done: Pay the bill (inbox.delete)')
  })
  it('that is refused stays, with what was picked', async () => {
    const page = await show({ ...server(), [`POST ${INBOX}/sort`]: () => refused(409, 'CAPTURE_LEFT', 'it stays in the Inbox', 'Pick another kind.') })
    await page.click(page.the('.sort-card .choice', 'idea'))
    await page.press('Alt+S')
    expect([notice.value?.text, at(page), picked(page)]).toEqual(['it stays in the Inbox', 'Load failed', 'idea'])
  })
  it('that went elsewhere meanwhile leaves its place to the one after it', async () => {
    const shown = [...SOME]
    const page = await show({ ...server(), [INBOX]: () => ({ captures: shown, waiting: shown.length, kinds: ['note'] }) })
    await page.press('ArrowDown')
    shown.splice(1, 1)
    await later(10_100)
    expect([at(page), isOn('Thought C')]).toEqual(['Thought C', true])
  })
  it('is filed from its row with the mouse as it is suggested, whatever is picked beside', async () => {
    const page = await show()
    await page.click(page.all('.captures > li')[1]?.querySelector('button') as HTMLElement)
    expect(sent(page)).toEqual([{ captures: ['B'], as_: 'task', initiative: 'I1' }])
  })
  it('is filed once when its card is pressed too, while its row’s press is on its way', async () => {
    const sort = `POST ${INBOX}/sort`
    const { [sort]: answer, ...others } = server()
    let done = () => {}
    const page = await show({ ...others, [sort]: async (asked: Asked) => {
      await new Promise<void>((give) => { done = give })
      return (answer as (asked: Asked) => unknown)(asked)
    } })
    const useIt = page.all('.captures > li')[1]?.querySelector('button') as HTMLElement
    useIt.focus() // as a click does
    await page.click(useIt)
    expect(at(page)).toBe(SOME[1]?.name)
    await page.press('Alt+S')
    done()
    await settled()
    done()
    await rest()
    expect(sent(page)).toEqual([{ captures: ['B'], as_: 'task', initiative: 'I1' }])
    expect(names(page)).toHaveLength(SOME.length - 1)
  })
})

describe('what one is called, when it is due and its tags', () => {
  const LINE = { title: 'Call Anna', read: [{ what: 'day', words: 'fri', value: '2026-12-25' }, { what: 'priority', words: '!high', value: 'high' }, { what: 'tag', words: '#oracle', value: 'oracle' }], left: [], read_on: '2026-12-22' }
  const NOTE = capture('B', { name: 'Call Anna fri !high #oracle', tags: 'dwh', suggested: 'task', why: 'it ends in a day or a priority' })
  const one = (more: Answers = {}) => show({ ...server([NOTE, capture('C')]), [`POST ${INBOX}/line`]: LINE, ...more })
  const field = (page: ShownPage, label: string) => page.the('.sort-card label', label).querySelector('input') as HTMLInputElement
  const day = (page: ShownPage) => page.all('.sort-card input.day')[0] as HTMLInputElement | undefined
  const type = async (input: HTMLInputElement | undefined, text: string) => {
    if (!input) throw new Error('no such field')
    input.value = text
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await settled()
  }
  it('are filled in with what the capture says, by the day it was captured, and nothing of it is asked for', async () => {
    const page = await one()
    expect(page.of('/inbox/line', 'POST').map(({ body }) => body)).toEqual([{ text: NOTE.name, kind: 'task', read_on: '2026-12-22' }])
    expect([field(page, 'Title').value, day(page)?.value, field(page, 'Tags').value]).toEqual(['Call Anna', '2026-12-25', 'dwh, oracle'])
    expect(card(page)).toContain('Files it as a task in Tasks, due Fri 25 Dec, of high priority, with #dwh #oracle.')
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['B'], as_: 'task' }])
  })
  it('are filed as they are said, and only what was said is', async () => {
    const page = await one()
    await type(field(page, 'Title'), 'Ring Anna fri')
    expect(field(page, 'Title').value).toBe('Ring Anna fri')
    await page.click(page.the('.sort-card button', 'Tomorrow'))
    await type(field(page, 'Tags'), 'dwh, #exit,')
    expect(field(page, 'Tags').value).toBe('dwh, #exit,')
    expect(card(page)).toContain('Files it as a task in Tasks, due tomorrow, of high priority, with #dwh #exit.')
    await page.press('ArrowDown', page.all('.captures a')[0]) // what is said of one stays with it
    expect([field(page, 'Title').value, field(page, 'Tags').value, day(page)]).toEqual(['Thought C', '', undefined])
    await page.press('ArrowUp', page.all('.captures a')[1])
    expect([field(page, 'Title').value, field(page, 'Tags').value]).toEqual(['Ring Anna fri', 'dwh, exit'])
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['B'], as_: 'task', title: 'Ring Anna fri', due: 'tomorrow', tags: ['dwh', 'exit'] }])
  })
  it('are never those of the one before, while what a title says is asked for', async () => {
    const page = await one({ ...server([NOTE, capture('C', { name: 'Reply to Bo mon', captured: '2026-12-17T12:00:00.000+00:00', suggested: 'task', why: 'it begins with something to do' })]), [`POST ${INBOX}/line`]: ({ body }: Asked) => ((body as { text: string }).text === NOTE.name ? LINE : new Promise(() => undefined)) })
    await page.press('ArrowDown')
    expect([field(page, 'Title').value, field(page, 'Tags').value, day(page)?.value]).toEqual(['Reply to Bo mon', '', ''])
    expect(page.of('/inbox/line', 'POST').at(-1)?.body).toEqual({ text: 'Reply to Bo mon', kind: 'task', read_on: '2026-12-17' }) // the Monday that was meant then
  })
  it('a day is typed or taken away, and is of a task alone; no tag is said as that', async () => {
    const page = await one()
    await type(day(page), '4 Jan')
    expect(card(page)).toContain('due 4 Jan')
    await type(day(page), '')
    expect(card(page)).toContain('Files it as a task in Tasks, of high priority')
    await type(field(page, 'Tags'), '')
    await page.click(page.the('.sort-card .choice', 'idea'))
    expect([day(page), field(page, 'Title').value]).toEqual([undefined, NOTE.name])
    expect(card(page)).toContain('Files it as an idea in the knowledge base.')
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['B'], as_: 'idea', tags: [''] }])
  })
  it('a task and a file have only their tags here', async () => {
    const page = await show({ ...server([capture('D', { type: 'task', kind: 'task', tags: 'oracle' })]) })
    expect(page.all('.sort-card label').map((label) => label.textContent?.trim())).toEqual(['Tags'])
    await type(field(page, 'Tags'), 'oracle, dwh')
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['D'], as_: 'task', tags: ['oracle', 'dwh'] }])
  })
})

describe('several of them', () => {
  const tickAll = (page: ShownPage) => page.click(page.the('.inbox label.check', 'Select all'))
  it('are filed as each is suggested, in one change; what has no suggestion stays, and stays ticked', async () => {
    const page = await show()
    await tickAll(page)
    expect(card(page)).toContain('Sort 4 captures')
    expect(picked(page)).toBe('as suggested')
    await page.press('Alt+W')
    expect(card(page)).toContain('3 captures would be filed, 1 would stay.')
    expect(names(page)).toHaveLength(4)
    await page.press('Alt+S')
    expect(sent(page)).toEqual([{ captures: ['A', 'B', 'C', 'D'], suggested: true, dry_run: true }, { captures: ['A', 'B', 'C', 'D'], suggested: true }])
    expect(notice.value?.text).toContain('Filed 3 captures: 2 as tasks, 1 as a problem')
    expect(names(page)).toEqual(['Thought C'])
    await page.press('Ctrl+Z')
    expect(names(page)).toHaveLength(4)
  })
  it('are filed as one kind, or as what they are; a dry run is of what is picked now', async () => {
    const page = await show()
    await page.press(' ')
    await page.press('ArrowDown')
    await page.press(' ')
    await page.press('Alt+W')
    expect(card(page)).toContain('Nothing is changed yet')
    await page.click(page.the('.sort-card .choice', 'as it is'))
    expect(card(page)).not.toContain('Nothing is changed yet')
    await page.press('Alt+S')
    expect(sent(page)[1]).toEqual({ captures: ['A', 'B'] })
  })
  it('are deleted with one key, and one that a filter hides is left alone, and said', async () => {
    const page = await show()
    await tickAll(page)
    await page.type('Find a capture', 'thought')
    expect(page.text).toContain('2 more are ticked, but do not show')
    await page.press('ArrowDown')
    await page.press('Delete')
    expect(sent(page, 'delete')).toEqual([{ captures: ['C', 'D'] }])
    expect(notice.value?.text).toBe('Deleted 2 captures: 1 in the trash, 1 task dropped (inbox.delete)')
  })
  it('are none again with Alt+C, and the one the reader is at is sorted', async () => {
    const page = await show()
    await tickAll(page)
    await page.press('Alt+C')
    expect(card(page)).toContain('Sort this capture')
  })
  it('many that take their time are said to be on their way', async () => {
    let answer: (all: object) => void = () => undefined
    const lots = Array.from({ length: 30 }, (_, n) => capture(`N${n}`, { suggested: 'task', why: 'x' }))
    const page = await show({ ...server(lots), [`POST ${INBOX}/sort`]: () => new Promise<object>((done) => { answer = done }) })
    await page.press('Alt+G')
    expect(page.text).toContain('30 are on their way: that takes some seconds')
    answer({ ...REAL.inbox.sorted, ...undoneBy() })
    await later(600)
    expect(page.text).not.toContain('on their way')
  })
  it('all that have a suggestion are filed by one button, at most a hundred', async () => {
    const lots = Array.from({ length: 130 }, (_, n) => capture(`N${n}`, n % 13 ? { suggested: 'task', why: 'x' } : {}))
    const page = await show(server(lots))
    await page.press('Alt+G')
    const [{ captures, suggested }] = sent(page) as [Body]
    expect([captures.length, suggested, captures.includes('N0')]).toEqual([100, true, false])
    expect(page.the('.inbox label.check', '').textContent).toContain('Select all')
  })
})

describe('where nothing can be filed', () => {
  it('an archived tenant shows what waits, and says why', async () => {
    const levels = START.levels.map((one) => (one.name === 'acme' ? level('acme', 2, 'blue', { status: 'archived' }) : one))
    const page = await show({ ...server(), '/api/start': { ...START, levels } })
    expect(names(page)).toHaveLength(4)
    await page.press('Alt+S')
    await page.press('Alt+G')
    await page.press('Delete')
    expect([sent(page), sent(page, 'delete')]).toEqual([[], []])
  })
  it('Global has a count of each level, and never a title', async () => {
    const page = await show({ ...Object.fromEntries(['personal', 'acme', 'borealis'].map((of, n) => [`/api/levels/${of}/inbox/counts`, { waiting: n }])) }, '/global/inbox')
    expect(page.text).toContain('1 unsorted')
    expect(page.text).toContain('nothing to sort')
    expect(page.of('/inbox')).toEqual([])
  })
})

describe('the address of quick capture', () => {
  it('shows the level’s Inbox with the box over it, and is not come back to', async () => {
    const page = await show(server(), '/l/acme/capture')
    await settled()
    expect([page.all('dialog.capture-box').length, location.pathname]).toEqual([1, '/l/acme/inbox'])
  })
  it('in Global saves to Personal', async () => {
    const page = await show({}, '/global/capture')
    await settled()
    expect(page.all('dialog.capture-box')[0]?.textContent).toContain('Personal')
  })
})

it('what is said of a change is of what became of it', () => {
  const one = (name: string, now: string | null, more = {}) => ({ id: name, name, was: 'note', now, initiative: null, changes: !!now, why: now ? null : 'gone', ...more })
  const of = (...captures: Sorted['captures']): Sorted => ({ changed: captures.filter((each) => each.changes).length, left: 0, dry_run: false, captures })
  expect(filed(of(one('Bo', 'idea', { initiative: 'DWH' })), { id: 'X', name: 'Run 5' })).toBe('Filed as an idea in DWH, linked to Run 5: Bo (inbox.sort)')
  expect(filed(of(one('A', 'case study'), one('B', 'case study'), one('C', 'meeting notes'), one('D', null)), null)).toBe('Filed 3 captures: 2 as case studies, 1 as meeting notes (inbox.sort)')
  expect(deleted(of(one('Call', 'dropped')))).toBe('Dropped the task: Call (inbox.delete)')
  expect(deleted(of(one('A', 'dropped'), one('B', 'done'), one('C', 'trash')))).toBe('Deleted 3 captures: 1 in the trash, 1 task dropped, 1 task still done, only out of the Inbox (inbox.delete)')
  expect([would(one('A', 'note')), would(one('A', 'task', { initiative: 'DWH' })), would(one('A', null))]).toEqual(['stays a note', 'note → task, in DWH', 'stays: gone'])
  expect([a('idea'), a('task'), a('meeting notes')]).toEqual(['an idea', 'a task', 'meeting notes'])
  expect(REAL.inbox.found.kinds).toContain('runbook')
})
