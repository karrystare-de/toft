// Two texts beside each other: two documents, each with its keys, its text and its save, and one document
// twice, which is one text that both sides show (`keeper.ts`).
import { undo } from '@codemirror/commands'
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { watch } from 'vue'
import { hide, notice } from '../src/notices'
import { keepers } from '../src/screens/documents/keeper'
import type { Document } from '../src/screens/documents/shapes'
import { beside } from '../src/tabs'
import { artifactOf, REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage, undoneBy } from './page'

const { documents: DOCS } = REAL
const AT = '/api/levels/acme/documents'
const [ONE, TWO] = [DOCS.document.id, '01TWO']
type Kept = Document & { text: string }
let has: Record<string, Kept>

/** A server of two documents that takes what is typed in them, and of whatever is asked for as new. */
function served(more: Answers = {}): Answers {
  const made = (id: string, title: string, text: string): Kept => ({ ...DOCS.document, id, title, text, edit: 1, latest: 1 })
  has = { [ONE]: made(ONE, 'One', '# One\n\nFirst line.\n'), [TWO]: made(TWO, 'Two', '# Two\n\nIts line, by [[One]].\n') }
  const answers: Answers = { [`${AT}/words`]: DOCS.words, [AT]: DOCS.list, [`${AT}/daily/today`]: REAL.daily.offered }
  const about = (id: string) => ({ edit: has[id]?.edit, draft: has[id]?.draft, draft_at: null, latest: has[id]?.latest })
  function serve(id: string): void {
    const one = () => has[id] as Kept
    const write = (text: string) => { if (text !== one().text) has[id] = { ...one(), text, edit: one().edit + 1, draft: true } }
    /** As `docs` does: a text that was made from another one than the document has is not taken. */
    const take = ({ text, base }: { text?: string; base?: number }): Response | null => {
      if (text === undefined || text === one().text) return null
      if (base !== undefined && base !== one().edit) return Response.json(DOCS.stale, { status: 409 })
      write(text)
      return null
    }
    Object.assign(answers, {
      [`${AT}/${id}`]: ({ query }: Asked) => (query.unless_edit === String(one().edit) ? { ...one(), text: null } : one()),
      [`POST ${AT}/${id}/draft`]: ({ body }: Asked) => take(body as object) ?? { ...DOCS.drafted, ...about(id) },
      [`POST ${AT}/${id}/save`]: ({ body }: Asked) => {
        const { from_version, ...text } = body as { from_version?: number; text?: string }
        if (from_version) write(`the text of ${from_version}\n`)
        const refused = take(text)
        if (refused) return refused
        const isNew = one().draft
        has[id] = { ...one(), latest: one().latest + (isNew ? 1 : 0), draft: false }
        return { ...DOCS.saved, ...about(id), version: one().latest, new: isNew, ...(from_version ? undoneBy() : {}) }
      },
      [`POST ${AT}/${id}/rename`]: ({ body }: Asked) => {
        has[id] = { ...one(), title: (body as { to: string }).to }
        return { changed: 0, ...undoneBy() }
      },
      [`POST ${AT}/${id}/place`]: ({ body }: Asked) => { has[id] = { ...one(), place: body as Document['place'] }; return {} },
      [`POST ${AT}/${id}/aside`]: { mine: 7, theirs: 8, edit: 9 },
      [`${AT}/${id}/versions`]: DOCS.versions,
      [`${AT}/${id}/diff`]: DOCS.diff,
      [`POST ${AT}/${id}/follow`]: { names: { ...DOCS.followed.names, id: ONE, heading: null }, warnings: [] },
      [`POST /api/levels/acme/artifacts/${id}/visit`]: {},
      [`/api/levels/acme/artifacts/${id}`]: { ...artifactOf('linked'), artifact: { ...artifactOf('linked').artifact, id, type: 'document' } },
    })
  }
  serve(ONE)
  serve(TWO)
  serve('NEW')
  answers[`POST ${AT}/new`] = ({ body }: Asked) => {
    const { title, text } = body as { title: string; text: string }
    has.NEW = made('NEW', title, text)
    return { id: 'NEW', title, edit: 1, version: 1, ...undoneBy() }
  }
  return Object.assign(answers, more)
}

const box = (page: ShownPage, at: number) => page.all('.editor')[at] as HTMLElement
function editor(page: ShownPage, at: number): EditorView {
  const view = EditorView.findFromDOM(box(page, at)?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  if (!view) throw new Error(`no editor at ${at}: ${page.text}`)
  return view
}
const text = (page: ShownPage, at: number) => editor(page, at).state.doc.toString()
const texts = (page: ShownPage) => page.all('.editor').map((_, at) => text(page, at))
/** Letters that come at the end of the text on the side `at`, where the cursor goes with them. */
function type(page: ShownPage, at: number, letters: string): void {
  for (const letter of letters) {
    const { length } = editor(page, at).state.doc
    editor(page, at).dispatch({ changes: { from: length, insert: letter }, selection: { anchor: length + 1 }, userEvent: 'input.type' })
  }
}
const posted = (page: ShownPage, id: string, what: string) => page.of(`${id}/${what}`, 'POST').map(({ body }) => body as Record<string, unknown>)
const titles = (page: ShownPage) => page.all('h1').map((one) => one.textContent)
const notices = (page: ShownPage) => page.all('.notice').map((one) => one.textContent).join()
const there = (page: ShownPage, count = 2) => vi.waitFor(async () => { await settled(); for (let at = 0; at < count; at += 1) editor(page, at) }, { timeout: 5000 })

/** One of them with the other one, or itself, beside it. */
async function both(id: string, more: Answers = {}): Promise<ShownPage> {
  const page = await open(`/l/acme/documents/${ONE}`, served(more))
  await there(page, 1)
  beside.value = { level: 'acme', place: `/l/acme/documents/${id}` }
  await there(page)
  return page
}

beforeEach(() => { vi.spyOn(document, 'hasFocus').mockReturnValue(true) })
afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  beside.value = null
  hide()
  close()
})

describe('one document on both sides', () => {
  it('is one text: what is typed on one side is on the other at once, and nobody is asked which goes on', async () => {
    const page = await both(ONE)
    type(page, 0, 'Left. ')
    expect(texts(page)).toEqual(['# One\n\nFirst line.\nLeft. ', '# One\n\nFirst line.\nLeft. '])
    type(page, 1, 'Right. ')
    type(page, 0, 'Left again.')
    await later(3000)
    const all = '# One\n\nFirst line.\nLeft. Right. Left again.'
    expect([texts(page), has[ONE]?.text]).toEqual([[all, all], all])
    expect(page.all('.unkept')).toEqual([])
    expect(new Set(posted(page, ONE, 'draft').map(({ writer }) => writer)).size).toBe(1)
    await later(12_000)
    expect(notices(page)).not.toContain('elsewhere')
    expect(page.all('.saved-line, .save-line').map((one) => one.textContent).filter((one) => one?.includes('elsewhere'))).toEqual([])
  })
  it('leaves the cursor of the other side at its words, and each side takes back what was typed there', async () => {
    const page = await both(ONE)
    editor(page, 1).dispatch({ selection: { anchor: 5 } }) // behind "# One"
    editor(page, 0).dispatch({ changes: { from: 0, insert: 'Before.\n' }, userEvent: 'input.type' })
    expect(editor(page, 1).state.selection.main.head).toBe(13)
    type(page, 1, 'Right.')
    undo(editor(page, 0))
    expect(texts(page)).toEqual(['# One\n\nFirst line.\nRight.', '# One\n\nFirst line.\nRight.'])
    undo(editor(page, 1))
    expect(texts(page)).toEqual(['# One\n\nFirst line.\n', '# One\n\nFirst line.\n'])
  })
  it('keeps how each line ends', async () => {
    const page = await both(ONE)
    const [mine] = keepers
    has[ONE] = { ...has[ONE] as Kept, text: 'one\r\ntwo\nthree\r\n', edit: 9 }
    await later(12_000)
    expect(mine?.text()).toBe('one\r\ntwo\nthree\r\n')
    type(page, 1, 'four\n')
    type(page, 0, 'five')
    expect(mine?.text()).toBe('one\r\ntwo\nthree\r\nfour\r\nfive')
  })
  it('keeps what is typed after a line with an odd end was deleted on the other side', async () => {
    const page = await both(ONE)
    has[ONE] = { ...has[ONE] as Kept, text: 'one\r\ntwo\r\nthree\n', edit: 9 }
    await later(12_000)
    editor(page, 0).dispatch({ changes: { from: 8, to: 14 }, userEvent: 'delete' })
    type(page, 1, ' HELLO')
    type(page, 0, ' there')
    await later(3000)
    expect([texts(page), has[ONE]?.text]).toEqual([['one\ntwo\n HELLO there', 'one\ntwo\n HELLO there'], 'one\r\ntwo\r\n HELLO there'])
    undo(editor(page, 0))
    undo(editor(page, 0))
    expect(texts(page)).toEqual(['one\ntwo\n HELLOthree\n', 'one\ntwo\n HELLOthree\n'])
    await later(3000)
    expect(has[ONE]?.text).toBe('one\r\ntwo\r\n HELLOthree\n')
  })
  it('keeps what one side has as somebody types in the other one, whose editor could not take it', async () => {
    const page = await both(ONE)
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const broken = vi.spyOn(editor(page, 1), 'dispatch').mockImplementation(() => { throw new RangeError('no such place') })
    type(page, 0, 'Left.')
    broken.mockRestore()
    await settled()
    expect([texts(page), page.text.match(/The editor did not take what you typed last/g)?.length]).toEqual([['# One\n\nFirst line.\nLeft.', '# One\n\nFirst line.\n'], 2])
    type(page, 1, '!') // it has the text again with that
    await settled()
    expect([texts(page), page.text.includes('did not take')]).toEqual([Array(2).fill('# One\n\nFirst line.\nLeft.'), false])
    type(page, 1, ' Right.')
    type(page, 0, ' Both.')
    await later(3000)
    expect([texts(page), has[ONE]?.text]).toEqual([Array(2).fill('# One\n\nFirst line.\nLeft. Right. Both.'), '# One\n\nFirst line.\nLeft. Right. Both.'])
  })
  it('is saved by either, once, and both say so', async () => {
    const page = await both(ONE)
    type(page, 0, 'More.')
    await page.press('Ctrl+S', box(page, 1))
    await settled()
    expect(posted(page, ONE, 'save')).toHaveLength(1)
    expect(has[ONE]).toMatchObject({ text: '# One\n\nFirst line.\nMore.', draft: false, latest: 2 })
    expect(page.text.match(/it is version 2/g)).toHaveLength(2)
  })
  it('goes on being kept as one side is closed, and no version is made for that', async () => {
    const page = await both(ONE)
    const [its] = keepers
    type(page, 1, 'Right. ')
    beside.value = null
    await settled()
    type(page, 0, 'Left.')
    await later(3000)
    expect([text(page, 0), has[ONE]?.text]).toEqual(['# One\n\nFirst line.\nRight. Left.', '# One\n\nFirst line.\nRight. Left.'])
    expect([keepers.size, [...keepers][0] === its, posted(page, ONE, 'save')]).toEqual([1, true, []])
    await page.press('Alt+3') // away from both
    await later(3000)
    expect([keepers.size, posted(page, ONE, 'save').length]).toEqual([0, 1])
  })
  it('that is given another text by one side has it on both, and says nothing of elsewhere', async () => {
    const page = await both(ONE)
    type(page, 0, 'More.')
    const [versions] = page.all<HTMLButtonElement>('main .document-panel .segment').filter((one) => one.textContent?.includes('Versions'))
    await page.click(versions as HTMLElement)
    await settled()
    for (const tick of page.all<HTMLInputElement>('main .version input').slice(0, 2)) await page.click(tick)
    await page.click(page.all('main .document-panel button').find((one) => one.textContent?.startsWith('Compare')) as HTMLElement)
    await settled()
    await page.click(page.all('button').find((one) => one.textContent?.startsWith('Restore')) as HTMLElement)
    await later(12_000)
    expect(texts(page)).toEqual([expect.stringMatching(/^the text of \d\n$/), text(page, 0)])
    expect(notices(page)).not.toContain('elsewhere')
  })
  it('that was changed elsewhere is said so once, and shown on both', async () => {
    const page = await both(ONE)
    type(page, 0, 'More.')
    await later(3000)
    has[ONE] = { ...has[ONE] as Kept, text: 'Theirs.\n', edit: 50 }
    await later(6000)
    expect(texts(page)).toEqual(['Theirs.\n', 'Theirs.\n'])
    expect(notices(page).match(/“One” was changed elsewhere/g)).toHaveLength(1)
    expect(page.text.match(/Changed elsewhere, and shown here/g)).toHaveLength(2)
  })
  it('asks once which text goes on, on both, and either answers', async () => {
    const page = await both(ONE)
    type(page, 0, 'Mine.')
    has[ONE] = { ...has[ONE] as Kept, text: 'Theirs.\n', edit: 50 }
    await later(3000)
    expect(page.all('.unkept')).toHaveLength(2)
    await page.click(page.all<HTMLButtonElement>('.beside-page .unkept button').find((one) => one.textContent?.includes('Go on with the other')) as HTMLElement)
    await settled()
    expect([texts(page), page.all('.unkept')]).toEqual([['Theirs.\n', 'Theirs.\n'], []])
  })
  it('whose text is let go has the document’s on both, and what is typed next is kept', async () => {
    const page = await both(ONE)
    const { [`POST ${AT}/${ONE}/draft`]: takes } = page.answers
    page.answers[`POST ${AT}/${ONE}/draft`] = () => refused(409, 'DOCUMENT_TRASHED', 'that document is in the trash', 'Restore it first.')
    type(page, 0, 'Lost.')
    await later(3000)
    await page.click(page.all<HTMLButtonElement>('.beside-page .unkept button').find((one) => one.textContent?.includes('Let it go')) as HTMLElement)
    await later(600) // a question takes no click at once
    await page.click(page.all('[role=alertdialog] button').find((one) => one.textContent?.includes('Let it go')) as HTMLElement)
    await there(page)
    expect(texts(page)).toEqual(['# One\n\nFirst line.\n', '# One\n\nFirst line.\n'])
    if (takes) page.answers[`POST ${AT}/${ONE}/draft`] = takes
    type(page, 1, 'Kept.')
    await later(3000)
    expect([texts(page), has[ONE]?.text]).toEqual([['# One\n\nFirst line.\nKept.', '# One\n\nFirst line.\nKept.'], '# One\n\nFirst line.\nKept.'])
  })
  it('that goes on as a new one does so on the side that asked, and the other has the document again', async () => {
    const page = await both(ONE, { [`POST ${AT}/${ONE}/draft`]: () => refused(409, 'DOCUMENT_TRASHED', 'that document is in the trash', 'Restore it first.') })
    type(page, 0, 'Mine.')
    await later(3000)
    await page.click(page.all<HTMLButtonElement>('main .unkept button').find((one) => one.textContent?.includes('Keep it as a new document')) as HTMLElement)
    await vi.waitFor(async () => { await settled(); expect(location.pathname).toBe(`/l/acme/documents/NEW`) }, { timeout: 5000 })
    await there(page)
    expect(texts(page)).toEqual(['# One\n\nFirst line.\nMine.', '# One\n\nFirst line.\n'])
    type(page, 0, ' On.')
    await later(3000)
    expect([has.NEW?.text, has[ONE]?.text, text(page, 1)]).toEqual(['# One\n\nFirst line.\nMine. On.', '# One\n\nFirst line.\n', '# One\n\nFirst line.\n'])
    await page.click(page.link('Knowledge home'))
    await later(3000)
    expect([...keepers].map(({ id }) => id)).toEqual([ONE]) // the new one's ended with its page: the other side has left it
  })
  it('says once that a link of it has another name', async () => {
    const page = await both(ONE)
    type(page, 0, 'More.')
    await later(3000)
    const told: string[] = []
    const stop = watch(notice, (now) => { if (now) told.push(now.text) }, { flush: 'sync' })
    has[ONE] = { ...has[ONE] as Kept, text: 'By [[Two]].\n', edit: 50, renamed: true }
    await later(6000)
    stop()
    expect([texts(page), told]).toEqual([Array(2).fill('By [[Two]].\n'), [expect.stringContaining('has another title now')]])
  })
})

describe('a task that is made of a line on one side', () => {
  const LINE = '- [ ] Ask Ana'
  const LINKED = `${LINE} [[task:Ask Ana|task]]`
  /** The text with that line, and its key pressed on the right side: the server has made it, and says so once told. */
  async function making(): Promise<[page: ShownPage, says: () => Promise<void>]> {
    let come = (): void => undefined
    const comes = new Promise<void>((now) => { come = () => { now() } })
    const page = await both(ONE, { [`POST ${AT}/${ONE}/make_task`]: async () => {
      const was = has[ONE] as Kept
      has[ONE] = { ...was, text: was.text.replace(LINE, LINKED), edit: was.edit + 1 }
      const { edit } = has[ONE]
      await comes
      return { ...REAL.in_text.task_made, task_title: 'Ask Ana', due: null, edit, ...undoneBy() }
    } })
    type(page, 1, LINE)
    await later(3000)
    editor(page, 1).focus()
    editor(page, 1).contentDOM.dispatchEvent(new KeyboardEvent('keydown', { key: '>', keyCode: 190, ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true }))
    await settled()
    expect(has[ONE]?.text).toContain(LINKED)
    return [page, async () => { come(); await settled() }]
  }
  it('is no change from elsewhere for the other side, that has the text before its answer', async () => {
    const [page, says] = await making()
    await later(6000)
    expect([texts(page), notices(page)]).toEqual([Array(2).fill(`# One\n\nFirst line.\n${LINKED}`), expect.not.stringContaining('elsewhere')])
    await says()
    expect(page.text).not.toContain('hanged elsewhere')
  })
  it('nor is its link, that comes into what is typed on the other side', async () => {
    const [page, says] = await making()
    page.answers[`POST ${AT}/${ONE}/draft`] = ({ body }: Asked) => {
      const { text: typed, base } = body as { text: string; base: number }
      const was = has[ONE] as Kept
      expect(base).toBeLessThan(was.edit)
      has[ONE] = { ...was, text: typed.replace(LINE, LINKED), edit: was.edit + 1, draft: true }
      return { ...DOCS.drafted, edit: was.edit + 1, draft: true, latest: was.latest, text: has[ONE].text, renamed: false }
    }
    type(page, 0, ' too')
    await says()
    await later(3000)
    expect([texts(page), page.text.includes('elsewhere')]).toEqual([Array(2).fill(`# One\n\nFirst line.\n${LINKED} too`), false])
  })
})

/** The server says what `path` is only once this is called. */
function heldBack(page: ShownPage, path: string): () => void {
  const { [path]: answers } = page.answers
  let come = (): void => undefined
  const comes = new Promise<void>((now) => { come = () => { now() } })
  page.answers[path] = async (asked: Asked): Promise<unknown> => { await comes; return typeof answers === 'function' ? answers(asked) : answers }
  return come
}
const cursor = (page: ShownPage, at: number) => editor(page, at).state.selection.main.head

describe('a second side takes over what the first one knows', () => {
  it('the place of the cursor, also of one that didn’t rest yet, and before anything is answered', async () => {
    const page = await open(`/l/acme/documents/${ONE}`, served())
    await there(page, 1)
    editor(page, 0).dispatch({ selection: { anchor: 12 } })
    heldBack(page, `${AT}/${ONE}`)
    beside.value = { level: 'acme', place: `/l/acme/documents/${ONE}` }
    await there(page)
    expect([cursor(page, 1), titles(page)]).toEqual([12, ['One', 'One']])
  })
  it('that nothing can be typed in it, before anything is answered', async () => {
    for (const [is, why] of [[{ status: 'trashed' }, 'It is in the trash'], [{ level: 'personal', read_only: true }, 'Personal’s is read-only']] as const) {
      const answers = served()
      has[ONE] = { ...has[ONE] as Kept, ...is }
      const page = await open(`/l/acme/documents/${ONE}`, answers)
      await there(page, 1)
      heldBack(page, `${AT}/${ONE}`)
      beside.value = { level: 'acme', place: `/l/acme/documents/${ONE}` }
      await there(page)
      expect([0, 1].map((at) => editor(page, at).state.readOnly)).toEqual([true, true])
      expect(page.all('.beside-page').map((one) => one.textContent)).toEqual([expect.stringContaining(why)])
      beside.value = null
      close()
    }
  })
  it('and that since the first one was opened, not as it was then', async () => {
    const page = await open(`/l/acme/documents/${ONE}`, served())
    await there(page, 1)
    has[ONE] = { ...has[ONE] as Kept, status: 'trashed' }
    await later(6000)
    heldBack(page, `${AT}/${ONE}`)
    beside.value = { level: 'acme', place: `/l/acme/documents/${ONE}` }
    await there(page)
    expect([0, 1].map((at) => editor(page, at).state.readOnly)).toEqual([true, true])
  })
  it('and so does a page that is opened again while its text is not kept yet', async () => {
    const busy = () => refused(503, 'STORE_BUSY', 'the store is busy', 'Wait.')
    const page = await open(`/l/acme/documents/${ONE}`, served({ [`POST ${AT}/${ONE}/draft`]: busy, [`POST ${AT}/${ONE}/save`]: busy }))
    await there(page, 1)
    type(page, 0, 'More.')
    editor(page, 0).dispatch({ selection: { anchor: 12 } })
    await page.press('Alt+3')
    heldBack(page, `${AT}/${ONE}`)
    expect(page.all('.editor')).toEqual([])
    beside.value = { level: 'acme', place: `/l/acme/documents/${ONE}` }
    await there(page, 1)
    expect([text(page, 0), cursor(page, 0), titles(page).at(-1)]).toEqual(['# One\n\nFirst line.\nMore.', 12, 'One'])
  })
  it('two that change sides stand where they stood', async () => {
    const page = await both(TWO)
    editor(page, 0).dispatch({ selection: { anchor: 12 } })
    editor(page, 1).dispatch({ selection: { anchor: 9 } })
    for (const [names, places] of [[['Two', 'One'], [9, 12]], [['One', 'Two'], [12, 9]]] as const) {
      await page.click(page.button('Swap sides'))
      await vi.waitFor(async () => { await there(page); expect(titles(page)).toEqual(names) }, { timeout: 5000 })
      expect([0, 1].map((at) => cursor(page, at))).toEqual(places)
    }
  })
})

describe('an address that names a document by something else than its id', () => {
  const PLAN = '/l/acme/documents/Plan'
  /** Which text `Plan` is: by its title, or as `@last` is. */
  let is = ONE
  const named = (): Answers => {
    is = ONE
    const answers = served()
    return Object.assign(answers, { [`${AT}/Plan`]: (asked: Asked) => (answers[`${AT}/${is}`] as (of: Asked) => unknown)(asked) })
  }
  it('has one keeper of its text, whatever is typed as it is asked again, and goes on with that document', async () => {
    const page = await open(PLAN, named())
    await there(page, 1)
    const [its] = keepers
    for (let i = 0; i < 5; i += 1) {
      type(page, 0, `${i}`)
      await later(2600)
    }
    is = TWO // another one is the last now
    await later(6000)
    type(page, 0, '!')
    await later(3000)
    expect([text(page, 0), has[ONE]?.text, has[TWO]?.edit]).toEqual(['# One\n\nFirst line.\n01234!', '# One\n\nFirst line.\n01234!', 1])
    expect([keepers.size, [...keepers][0] === its, titles(page)]).toEqual([1, true, ['One']])
  })
  it('is the same text as the document beside it under its id, and says once that it was changed elsewhere', async () => {
    const page = await open(PLAN, named())
    await there(page, 1)
    beside.value = { level: 'acme', place: `/l/acme/documents/${ONE}` }
    await there(page)
    type(page, 0, 'Left.')
    type(page, 1, ' Right.')
    await later(3000)
    expect([keepers.size, texts(page), has[ONE]?.text]).toEqual([1, Array(2).fill('# One\n\nFirst line.\nLeft. Right.'), '# One\n\nFirst line.\nLeft. Right.'])
    has[ONE] = { ...has[ONE] as Kept, text: 'Theirs.\n', edit: 50 }
    await later(6000)
    expect([texts(page), notices(page).match(/was changed elsewhere/g)?.length]).toEqual([['Theirs.\n', 'Theirs.\n'], 1])
  })
})

describe('two documents beside each other', () => {
  it('are typed in and kept each by itself', async () => {
    const page = await both(TWO)
    type(page, 0, 'In one.')
    type(page, 1, 'In two.')
    type(page, 0, ' And on.')
    await later(3000)
    expect([has[ONE]?.text, has[TWO]?.text]).toEqual(['# One\n\nFirst line.\nIn one. And on.', '# Two\n\nIts line, by [[One]].\nIn two.'])
    expect(texts(page)).toEqual([has[ONE]?.text, has[TWO]?.text])
  })
  it('have their keys where the focus is: a version, a name, the find, the way into the text', async () => {
    const page = await both(TWO)
    type(page, 0, 'In one.')
    type(page, 1, 'In two.')
    box(page, 1).focus()
    await page.press('Ctrl+S', box(page, 1))
    await settled()
    expect([posted(page, ONE, 'save').length, posted(page, TWO, 'save').length]).toEqual([0, 1])
    await page.press('F2', box(page, 1))
    expect([page.all('main .row input').length, page.all<HTMLInputElement>('.beside-page .row input')[0]?.value]).toEqual([0, 'Two'])
    await page.press('Escape')
    const finds = () => [0, 1].map((at) => !!box(page, at).shadowRoot?.querySelector('.cm-search'))
    await page.press('Ctrl+F', box(page, 1))
    expect(finds()).toEqual([false, true])
    ;(page.all('main .document-acts button')[0] as HTMLElement).focus() // of the first one
    await page.press('Ctrl+S')
    await settled()
    expect([posted(page, ONE, 'save').length, posted(page, TWO, 'save').length]).toEqual([1, 1])
    await page.press('Alt+E')
    expect(document.activeElement).toBe(box(page, 0))
  })
  it('have the text again that each was left in, on the key that goes to the other side', async () => {
    const page = await both(TWO)
    editor(page, 0).focus()
    editor(page, 1).focus() // by the mouse
    const at = () => [0, 1].map((nth) => document.activeElement === box(page, nth))
    await page.press('Alt+V')
    expect(at()).toEqual([true, false])
    await page.press('Alt+V')
    expect(at()).toEqual([false, true])
    ;(page.all('.beside-page .document-acts button')[0] as HTMLElement).focus() // it was left at a button
    await page.press('Alt+V')
    await page.press('Alt+V')
    expect([at(), document.activeElement?.className]).toEqual([[false, false], 'beside-page'])
  })
  it('open a link of theirs on their own side', async () => {
    const page = await both(TWO)
    const view = editor(page, 1)
    view.dispatch({ selection: { anchor: text(page, 1).indexOf('One]]') + 1 } })
    await page.press('Ctrl+Enter', view.contentDOM)
    await vi.waitFor(async () => { await settled(); expect(titles(page)).toEqual(['One', 'One']) }, { timeout: 5000 })
    expect(location.pathname).toBe(`/l/acme/documents/${ONE}`)
  })
  it('change sides with what was typed, and each keeps its own', async () => {
    const page = await both(TWO)
    type(page, 0, 'In one.')
    type(page, 1, 'In two.')
    await page.click(page.button('Swap sides'))
    await vi.waitFor(async () => { await there(page); expect(titles(page)).toEqual(['Two', 'One']) }, { timeout: 5000 })
    expect(texts(page)).toEqual(['# Two\n\nIts line, by [[One]].\nIn two.', '# One\n\nFirst line.\nIn one.'])
    await later(3000)
    expect([has[ONE]?.text, has[TWO]?.text]).toEqual(['# One\n\nFirst line.\nIn one.', '# Two\n\nIts line, by [[One]].\nIn two.'])
    expect(notices(page)).not.toContain('elsewhere')
  })
})
