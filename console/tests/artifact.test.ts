// The page of any artifact: what it is, what it links to, the runs that touched it, and its changes,
// each a run that Undo takes back.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { openIn } from '../src/screens/artifacts/address'
import { artifactOf, REAL } from './answers'
import { type Answers, type Asked, close, focused, later, level, madeBy, open, refused, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const linked = artifactOf('linked')
const ID = linked.artifact.id
const AT = `${LEVEL}/artifacts/${ID}`
const RUN = REAL.changed.runs_made?.[0]?.run_id ?? ''
const project = { ...linked, artifact: { ...linked.artifact, type: 'project' } }
const ANSWERS: Answers = {
  [AT]: linked, [`${AT}/runs`]: REAL.touched, [`${LEVEL}/artifacts/words`]: REAL.words, [`POST ${AT}/visit`]: {},
  [`${LEVEL}/artifacts/counts`]: REAL.artifact_counts, [`${LEVEL}/artifacts`]: REAL.artifacts,
}
type Page = Awaited<ReturnType<typeof open>>
const show = (more: Answers = {}, id = ID) => open(`/l/acme/artifacts/${encodeURIComponent(id)}`, { ...ANSWERS, ...more })
const card = (page: Page, name: string) => page.the(`section[aria-label="${name}"]`, '')
const did = (page: Page) => page.asked.filter((a) => a.method === 'POST' && !a.path.includes('/drafts/') && !a.path.endsWith('/visit')).map((a) => [a.path.replace(`${LEVEL}/`, ''), a.body])
const changes = (path: string, more = {}): Answers => ({ [`POST ${LEVEL}/${path}`]: { ...REAL.changed, ...more }, [`POST ${LEVEL}/changes/${RUN}/undo`]: {} })
const notice = (page: Page) => page.all('.notice').map((e) => e.textContent).join()

describe('an artifact’s page', () => {
  it('says what it is', async () => {
    const page = await show()
    expect(page.the('h1', '').textContent).toBe('sales')
    expect(card(page, 'Description').textContent).toContain('What the <b>sales</b> reports are made of.')
    expect(page.all('main .described b')).toEqual([])
    const facts = Object.fromEntries(page.all('main dt').map((dt) => [dt.textContent, dt.nextElementSibling?.textContent]))
    expect(facts).toMatchObject({ Type: 'scope', Module: 'storage', Level: 'acme', Classification: '–', 'Made in': 'main', Id: ID })
    expect(page.all('main .tag').map((e) => e.firstChild?.textContent?.trim())).toEqual(['#orders', '#orders/eu'])
    expect(document.title).toBe('sales · acme · toft')
  })
  it('opens a query on its own page, while it has one', async () => {
    const query = (status: string) => ({ ...linked, artifact: { ...linked.artifact, type: 'query', name: 'orders', status } })
    expect((await show({ [AT]: query('active') })).link('Open the query').getAttribute('href')).toBe('/l/acme/queries/orders')
    close()
    expect((await show({ [AT]: query('archived') })).text).not.toContain('Open the query')
  })
  it('shows its links both ways with their types, and one that is broken', async () => {
    const page = await show()
    const sides = page.all('.links').map((e) => e.querySelector('.choices-name')?.textContent)
    expect(sides).toEqual([
      `From this · ${linked.links.filter((link) => link.direction === '->').length}`,
      `To this · ${linked.links.filter((link) => link.direction === '<-').length}`,
    ])
    const raw = page.the('.link', 'derived_from')
    expect(raw.querySelector('a')?.getAttribute('href')).toBe('/l/acme/storage/scopes/raw')
    const broken = page.the('.link', 'Broken:')
    expect(broken.querySelector('a')).toBeNull()
    expect(broken.textContent).toContain('Remove it')
  })
  it('a link to a run opens the run', async () => {
    const run = { ...linked.links[0], link_id: 'L', id: 'run:R1', name: '', end_type: 'run', status: 'active' }
    const page = await show({ [AT]: { ...linked, links: [run] } })
    expect(page.the('.link a', 'run:R1').getAttribute('href')).toBe('/l/acme/runs/R1')
  })
  it('says what a run that touched it was about, when that is something else', async () => {
    const [run] = REAL.touched.runs
    const runs = [ID, 'sales', 'sales.orders\u202E', null].map((about, at) => ({ ...run, run_id: `R${at}`, about }))
    const page = await show({ [`${AT}/runs`]: { runs, more: false } })
    expect(page.all('section[aria-label="Runs that touched it"] tbody td:nth-child(2)').map((e) => e.querySelector('.under')?.textContent))
      .toEqual([undefined, undefined, 'sales.orders⟨202E⟩', undefined])
  })
  it('shows the runs that touched it, each opening on screen 28, and the way to all of them', async () => {
    const page = await show()
    const runs = card(page, 'Runs that touched it')
    expect([...runs.querySelectorAll('tbody a')].map((a) => a.getAttribute('href'))).toEqual(REAL.touched.runs.map((run) => `/l/acme/runs/${run.run_id}`))
    expect(page.link('All in Runs and jobs').getAttribute('href')).toBe(`/l/acme/runs?artifact=${ID}&children=1`)
  })
  it('says that runs that touched it were deleted, and never that none did', async () => {
    const deleted = 'The runs from before 2026-09-29 14:03:00 were deleted on 2026-12-28 15:20:00 (toft runs gc).'
    for (const runs of [REAL.touched.runs, []]) {
      const page = await show({ [`${AT}/runs`]: { runs, more: false, deleted } })
      expect(card(page, 'Runs that touched it').textContent).toContain(deleted)
      expect(page.text).not.toContain('No run of this level has touched it')
      close()
    }
    const page = await show({ [`${AT}/runs`]: { runs: [], more: false, deleted: null } })
    expect(page.text).toContain('No run of this level has touched it')
  })
  it('is among the recent ones from then on', async () => {
    const page = await show()
    expect(page.of('/visit', 'POST')).toHaveLength(1)
    await later(30_000)
    expect(page.of('/visit', 'POST')).toHaveLength(1)
  })
  it('that is gone says what to do next', async () => {
    const page = await show({ [AT]: refused(404, 'ARTIFACT_NOT_FOUND', `no artifact ${ID}`, 'Find them: toft artifacts find') })
    expect(page.the('.empty', '').textContent).toContain('This artifact is not here any more')
    expect(page.link('See the artifacts of acme').getAttribute('href')).toBe('/l/acme/artifacts')
    expect(page.all('main [role=alert]')).toEqual([])
  })
  it('that goes while it is open says so, and offers a search for its name', async () => {
    const page = await show()
    page.answers[AT] = refused(404, 'ARTIFACT_NOT_FOUND', 'no', 'Find them.')
    await later(15_000)
    expect(page.all('main h1')).toEqual([])
    expect(page.link('Search for its name').getAttribute('href')).toBe('/l/acme/search')
    await page.click(page.link('Search for its name'))
    expect(window.history.state.typed).toEqual({ text: 'sales' })
  })
})

describe('a change', () => {
  it('tags it, says so by its operation, and Undo takes back that run', async () => {
    const page = await show(changes(`artifacts/${ID}/tag`))
    await page.press('Alt+G')
    await page.fill('A tag; it may be nested: orders/daily', '#eu')
    await page.press('Enter')
    expect(notice(page)).toContain('Tagged #eu (artifacts.tag).')
    expect(focused()).toContain('Tag')
    await page.press('Alt+Z')
    expect(did(page)).toEqual([[`artifacts/${ID}/tag`, { tags: ['eu'] }], [`changes/${RUN}/undo`, {}]])
    expect(notice(page)).toContain('Undone: ')
  })
  it('offers the tags there are as they are, and shows what one hides', async () => {
    const bad = 'x\u202Ey'
    const page = await show({ [`${LEVEL}/artifacts/counts`]: { counts: [{ filter: 'tag', value: bad, artifacts: 2 }] }, ...changes(`artifacts/${ID}/tag`) })
    await page.press('Alt+G')
    await page.fill('A tag; it may be nested: orders/daily', 'x')
    expect(page.all('[role=option]').map((one) => one.textContent)).toEqual(['#x⟨202E⟩y'])
    await page.press('ArrowDown')
    await page.press('Enter')
    await page.press('Enter')
    expect(did(page)).toEqual([[`artifacts/${ID}/tag`, { tags: [bad] }]])
  })
  it('that was so already is no change, and has no Undo', async () => {
    const page = await show(changes(`artifacts/${ID}/tag`, { runs_made: undefined }))
    await page.press('Alt+G')
    await page.fill('A tag; it may be nested: orders/daily', 'orders')
    await page.press('Enter')
    expect(notice(page)).toContain('Nothing changed')
    expect(page.all('.notice button')).toHaveLength(1)
  })
  it('an Undo that can’t be done says why, with its hint', async () => {
    const page = await show({ ...changes(`artifacts/${ID}/tag`), [`POST ${LEVEL}/changes/${RUN}/undo`]: refused(409, 'CHANGED_SINCE', 'it was changed since', 'Change it by hand.') })
    await page.press('Alt+G')
    await page.fill('A tag; it may be nested: orders/daily', 'eu')
    await page.press('Enter')
    await page.press('Alt+Z')
    expect(notice(page)).toContain('It was changed since')
    expect(notice(page)).toContain('Change it by hand.')
  })
  it('removes a tag', async () => {
    const page = await show(changes(`artifacts/${ID}/untag`))
    await page.click(page.button('Remove the tag orders/eu'))
    expect(did(page)).toEqual([[`artifacts/${ID}/untag`, { tags: ['orders/eu'] }]])
  })
  it('describes it', async () => {
    const page = await show(changes(`artifacts/${ID}/describe`))
    await page.press('Alt+E')
    expect((document.activeElement as HTMLTextAreaElement).value).toBe(linked.artifact.description)
    await page.fill('Description', 'New.')
    await page.press('Ctrl+Enter')
    const was = linked.artifact.description
    const draft = expect.objectContaining({ of: ID, texts: { text: 'New.' }, was: { text: was } }) as unknown
    expect(did(page)).toEqual([[`artifacts/${ID}/describe`, { text: 'New.', was, draft }]])
    expect(page.all('textarea')).toEqual([])
  })
  it('a description that was not taken is not lost', async () => {
    const page = await show({ [`POST ${AT}/describe`]: refused(400, 'INVALID_PARAMS', 'it looks like a secret', 'Leave it out.') })
    await page.press('Alt+E')
    await page.fill('Description', 'New.')
    await page.press('Ctrl+Enter')
    expect(page.the('main .error', '').textContent).toContain('Leave it out.')
    expect((page.the('textarea', '') as HTMLTextAreaElement).value).toBe('New.')
  })
  it.each([['Alt+G', 'Tag'], ['Alt+E', 'Edit'], ['Alt+L', 'Add link'], ['Alt+S', 'Supersede']])(
    'that is left with Esc changes nothing and gives the focus back (%s)', async (keys, button) => {
      const page = await show()
      await page.press(keys)
      expect(document.activeElement?.tagName).toMatch(/INPUT|TEXTAREA/)
      await page.press('Escape')
      expect(focused()).toContain(button)
      expect(did(page)).toEqual([])
    })
  it('moves it to any stage, in one step', async () => {
    const page = await show({ ...changes(`artifacts/${ID}/stage`), [AT]: project })
    const stage = page.the('select', '') as HTMLSelectElement
    expect([...stage.options].map((option) => option.value)).toEqual(REAL.words.stages)
    stage.value = 'captured'
    stage.dispatchEvent(new Event('change'))
    await settled()
    expect(did(page)).toEqual([]) // each arrow of the list would be a run
    await page.press('Alt+K')
    expect(did(page)).toEqual([[`artifacts/${ID}/stage`, { stage: 'captured' }]])
    expect(notice(page)).toContain('sales is now captured (artifacts.set_stage).')
  })
  it.each([['active', 'Archive', 'Delete', 'Del'], ['archived', 'Unarchive', 'Alt+W', 'AltW'], ['superseded', 'Make active', 'Alt+W', 'AltW']])('of its status has a key for each way, %s: %s', async (status, name, keys, said) => {
    const page = await show({ ...changes(`artifacts/${ID}/status`), [AT]: { ...linked, artifact: { ...linked.artifact, status } } })
    expect(page.button(name).textContent).toBe(`${name}${said}`)
    await page.press(keys)
    expect(did(page)).toEqual([[`artifacts/${ID}/status`, { status: status === 'active' ? 'archived' : 'active' }]])
  })
  it('archives it by its key', async () => {
    const page = await show(changes(`artifacts/${ID}/status`))
    await page.press('Delete')
    expect(did(page)).toEqual([[`artifacts/${ID}/status`, { status: 'archived' }]])
    expect(notice(page)).toContain('Undo')
  })
  it('a query that pipelines run is archived or superseded after a question that names them', async () => {
    const query = { ...linked, artifact: { ...linked.artifact, type: 'query', name: 'orders', status: 'active' } }
    const uses = { pipelines: [], may: [], contracts: [], queries: [], said: ['One pipeline uses it: `daily` runs it in step db.'] }
    const page = await show({ ...changes(`artifacts/${ID}/status`), [AT]: query, [`${LEVEL}/pipelines/uses`]: uses })
    await page.press('Delete')
    expect(page.of('/pipelines/uses').map((asked) => asked.query)).toEqual([{ query: 'orders' }])
    expect(page.the('dialog', 'Archive it').textContent).toContain('`daily` runs it in step db. A pipeline that runs it fails until the query is active again.')
    await page.press('Enter') // the second of two quick presses
    expect(did(page)).toEqual([])
    await later(500)
    await page.press('Escape')
    expect(page.all('dialog')).toEqual([])
    expect(did(page)).toEqual([])
    await page.press('Delete')
    await later(500)
    await page.press('Enter')
    expect(did(page)).toEqual([[`artifacts/${ID}/status`, { status: 'archived' }]])
    let answer: (said: object) => void = () => undefined
    page.answers[`${LEVEL}/pipelines/uses`] = () => new Promise((done) => { answer = done })
    await later(500)
    await page.press('Alt+S')
    await page.press('Enter')
    await page.press('Enter')
    await page.press('Enter') // once more, before it is known
    expect(page.of('/pipelines/uses')).toHaveLength(3) // two for the archiving above
    answer(refused(500, 'CATALOG_CORRUPT', 'the pipelines are damaged', 'Restore them.'))
    await settled()
    expect(page.the('dialog', 'Supersede it').textContent).toContain('Whether a pipeline uses it is not known: the pipelines are damaged.')
    await later(500)
    await page.press('Enter')
    expect(did(page)[1]?.[1]).toMatchObject({ status: 'superseded' })
  })
  it('a query that no pipeline runs is archived at once, and one press at a time', async () => {
    const query = { ...linked, artifact: { ...linked.artifact, type: 'query', name: 'orders', status: 'active' } }
    let found: (answer: object) => void = () => undefined
    const page = await show({ ...changes(`artifacts/${ID}/status`), [AT]: query, [`${LEVEL}/pipelines/uses`]: () => new Promise((done) => { found = done }) })
    await page.press('Delete')
    await page.press('Delete')
    expect(page.of('/pipelines/uses')).toHaveLength(1)
    found({ pipelines: [], may: [], said: [] })
    await settled()
    expect(did(page)).toEqual([[`artifacts/${ID}/status`, { status: 'archived' }]])
    await later(500)
    await page.press('Delete')
    await page.click(page.the('.crumbs a', 'Artifacts')) // before the answer: nobody would see what is asked, or done
    found({ pipelines: [], may: [], said: [] })
    await settled()
    expect(did(page)).toHaveLength(1)
  })
  it('supersedes it with another of its type and level', async () => {
    const page = await show(changes(`artifacts/${ID}/status`))
    await page.press('Alt+S')
    expect(page.of('/artifacts').at(-1)?.query).toMatchObject({ type: 'scope', level: 'tenant' })
    expect(page.all('.picker [role=option]').map((e) => e.textContent).join()).not.toContain('sales') // not itself
    await page.press('Enter')
    await page.press('Enter')
    const [first] = REAL.artifacts.artifacts.filter((one) => one.id !== ID)
    expect(did(page)).toEqual([[`artifacts/${ID}/status`, { status: 'superseded', superseded_by: first?.id }]])
  })
  it('links it to what is found by part of its name, with a type of the fixed list', async () => {
    const page = await show({ ...changes(`artifacts/${ID}/link`), [`${LEVEL}/search`]: ({ query }: Asked) => ({ artifacts: [{ ...REAL.search.artifacts[0], id: 'T', name: `${query.text}-it` }], more: false }) })
    await page.press('Alt+L')
    expect([...(page.the('select[aria-label="Link type"]', '') as HTMLSelectElement).options].map((option) => option.value)).toEqual(REAL.words.links)
    await page.fill('Link type', 'depends_on')
    await page.fill('Link target', 'dwh')
    expect(page.all('.picker [aria-selected=true]')).toEqual([]) // it is not here yet
    await page.press('Enter') // nothing is picked of what was there before
    expect(did(page)).toEqual([])
    await later(200)
    await page.press('Enter')
    await page.press('Enter')
    expect(did(page)).toEqual([[`artifacts/${ID}/link`, { type: 'depends_on', target: 'T' }]])
    expect(notice(page)).toContain('Linked sales depends_on dwh-it (artifacts.link).')
    expect(focused()).toContain('Add link')
  })
  describe('one that was picked and left', () => {
    const OTHER = REAL.artifacts.artifacts.find((one) => one.id !== ID) as { id: string; name: string }
    const field = (page: Page, label: string) => page.the('input', label) as HTMLInputElement
    /** A server that has another name for it by then; it finds none by what was typed before. */
    const renamed = (more: Answers) => show({
      ...more, [`${LEVEL}/artifacts/${OTHER.id}`]: { ...linked, artifact: { ...linked.artifact, id: OTHER.id, name: 'its new name' } },
      [`${LEVEL}/search`]: { artifacts: [], more: false },
    })
    async function pickAndLeave(page: Page, key: string, label: string): Promise<void> {
      await page.press(key)
      await page.press('Enter')
      expect(field(page, label).value).toBe(OTHER.name)
      await page.press('Escape')
      await later(1000)
      await page.press(key)
      await settled()
    }
    it.each([
      ['supersedes it', 'Alt+S', 'What supersedes it', 'status', 'sales is superseded by its new name (artifacts.set_status).'],
      ['is linked to', 'Alt+L', 'Link target', 'link', 'Linked sales related_to its new name (artifacts.link).'],
    ])('is called as it is by now, where it %s', async (_, key, label, verb, says) => {
      const page = await renamed(changes(`artifacts/${ID}/${verb}`))
      await pickAndLeave(page, key, label)
      expect(field(page, label).value).toBe('its new name')
      expect(page.all('.picker [role=listbox]')).toEqual([]) // nothing is to be picked: no line says that there is none
      await page.press('Enter')
      expect(did(page)).toMatchObject([[`artifacts/${ID}/${verb}`, { [verb === 'link' ? 'target' : 'superseded_by']: OTHER.id }]])
      expect(notice(page)).toContain(says)
    })
    it.each([
      ['supersedes it', 'Alt+S', 'What supersedes it', 'status', { status: 'superseded', superseded_by: OTHER.id }],
      ['is linked to', 'Alt+L', 'Link target', 'link', { type: 'related_to', target: OTHER.id }],
    ])('is not taken before its name of now is there, and is as it was when that can not be read: what %s', async (_, key, label, verb, body) => {
      let say: ((answer: object) => void) | undefined
      const page = await show({ ...changes(`artifacts/${ID}/${verb}`), [`${LEVEL}/artifacts/${OTHER.id}`]: () => new Promise((answer) => { say = answer }) })
      await pickAndLeave(page, key, label)
      await page.press('Enter')
      expect(did(page)).toEqual([])
      say?.(refused(404, 'ARTIFACT_NOT_FOUND', 'there is none', 'Look.'))
      await settled()
      expect(field(page, label).value).toBe(OTHER.name)
      await page.press('Enter')
      expect(did(page)).toEqual([[`artifacts/${ID}/${verb}`, body]])
    })
    it.each([
      ['supersedes it', 'Alt+S', 'What supersedes it', 'status', 'superseded_by'], ['is linked to', 'Alt+L', 'Link target', 'link', 'target'],
    ])('is waited for no longer once another is picked: what %s', async (_, key, label, verb, as) => {
      const page = await show({ ...changes(`artifacts/${ID}/${verb}`), [`${LEVEL}/artifacts/${OTHER.id}`]: () => new Promise(() => undefined) })
      await pickAndLeave(page, key, label)
      await page.fill(label, '')
      await later(200)
      await page.press('ArrowDown')
      await page.press('Enter')
      const [, second] = REAL.artifacts.artifacts.filter((one) => one.id !== ID)
      expect(field(page, label).value).toBe(second?.name)
      await page.press('Enter')
      expect(did(page)).toMatchObject([[`artifacts/${ID}/${verb}`, { [as]: second?.id }]])
    })
    it('is picked no more once its field was emptied', async () => {
      const page = await show(changes(`artifacts/${ID}/status`))
      await page.press('Alt+S')
      await page.press('Enter')
      await page.fill('What supersedes it', '')
      expect(field(page, 'What supersedes it').value).toBe('')
      await page.click(page.the('.form-row button', 'Supersede'))
      expect(did(page)).toEqual([])
    })
  })
  it('removes a link of its owner, and not one a module wrote', async () => {
    const [mine] = linked.links.filter((link) => link.name === 'raw')
    const page = await show({
      ...changes(`links/${mine?.link_id}/unlink`), [AT]: { ...linked, links: [mine, { ...mine, link_id: 'M', type: 'produced_by', written_by: 'pipeline' }] },
    })
    expect(page.the('.link', 'produced_by').querySelector('button')).toBeNull()
    await page.click(page.the('.link button', 'Remove'))
    expect(did(page)).toEqual([[`links/${mine?.link_id}/unlink`, {}]])
    expect(document.activeElement).toBe(card(page, 'Links')) // its button went with it
  })
  it.each(['link', 'tag'])('takes no focus from its reader, who is at the next one by then: a %s', async (what) => {
    const [mine] = linked.links.filter((link) => link.name === 'raw')
    const now = { links: ['first', 'second'].map((name) => ({ ...mine, name, link_id: name })), tags: ['first', 'second'] }
    let done = () => {}
    const slowly = () => new Promise((give) => { done = () => {
      now[what === 'link' ? 'links' : 'tags'].splice(0, 1)
      give({ ...REAL.changed })
    } })
    const page = await show({
      [AT]: () => ({ ...linked, links: now.links, artifact: { ...linked.artifact, tags: now.tags } }),
      [`POST ${LEVEL}/links/first/unlink`]: slowly, [`POST ${AT}/untag`]: slowly,
    })
    const crossOf = (name: string) => (what === 'link' ? page.the('.link button', name) : page.button(`Remove the tag ${name}`))
    crossOf('first').focus()
    await page.click(crossOf('first'))
    const next = crossOf('second')
    next.focus()
    done()
    await settled()
    expect(page.all(what === 'link' ? '.link' : 'main .tag').map((one) => one.textContent).join()).not.toContain('first')
    expect(document.activeElement).toBe(next)
  })
  const press: [string, string, (page: Page) => Promise<void>][] = [
    ['Delete', 'status', async () => undefined],
    ['Enter', 'tag', async (page) => {
      await page.press('Alt+G')
      await page.fill('A tag; it may be nested: orders/daily', 'eu')
    }],
    ['Ctrl+Enter', 'describe', async (page) => {
      await page.press('Alt+E')
      await page.fill('Description', 'New.')
    }],
    ['Alt+K', 'stage', async (page) => page.fill('Stage', 'captured')], // of a project: only some have a stage
  ]
  it.each(press)('is made once for two quick presses, and keeps its Undo (%s: %s)', async (keys, what, ready) => {
    let say: (body: object) => void = () => undefined
    const later_ = () => new Promise<object>((ok) => { say = ok })
    const page = await show({ ...changes(`artifacts/${ID}/${what}`), [`POST ${AT}/${what}`]: later_, [AT]: project })
    await ready(page)
    await page.press(keys)
    await later(60)
    await page.press(keys)
    expect(did(page)).toHaveLength(1)
    say(REAL.changed)
    await settled()
    page.answers[`POST ${AT}/${what}`] = { ...REAL.changed, undo: null } // it is so by now
    await later(60)
    await page.press(keys) // nor when the answer came between the two
    expect(did(page)).toHaveLength(1)
    expect(notice(page)).toContain('Undo')
    expect(notice(page)).not.toContain('Nothing changed')
    await later(1000)
    await page.press('Delete', document.body) // the next one is made
    expect(did(page)).toHaveLength(2)
  })
  it('says that one is being made, while it takes long', async () => {
    const page = await show({ [`POST ${AT}/status`]: () => new Promise(() => undefined) })
    await page.press('Delete')
    expect(page.button('Archive').getAttribute('aria-disabled')).toBe('true')
    expect(page.button('Archive').textContent).toContain('A change of it is being made')
  })
  it('that can’t be undone any more shows what is there now', async () => {
    const page = await show({ ...changes(`artifacts/${ID}/tag`), [`POST ${LEVEL}/changes/${RUN}/undo`]: refused(409, 'CHANGED_SINCE', 'it was changed since', 'Change it by hand.') })
    await page.press('Alt+G')
    await page.fill('A tag; it may be nested: orders/daily', 'eu')
    await page.press('Enter')
    page.answers[AT] = { ...linked, artifact: { ...linked.artifact, description: 'By a notebook, meanwhile.' } }
    await page.press('Alt+Z')
    expect(card(page, 'Description').textContent).toContain('By a notebook, meanwhile.')
  })
  it('is undone in the level it was made in, wherever the reader is by then', async () => {
    const page = await show(changes(`artifacts/${ID}/status`))
    await page.press('Delete')
    await page.press('Alt+3')
    await page.press('Alt+Z')
    expect(did(page).at(-1)).toEqual([`changes/${RUN}/undo`, {}])
  })
  it('Esc leaves a form with nothing changed, and the focus is back on what opened it', async () => {
    const page = await show()
    for (const [keys, name] of [['Alt+G', 'Tag'], ['Alt+E', 'Edit'], ['Alt+L', 'Add link'], ['Alt+S', 'Supersede…']] as const) {
      await page.press(keys)
      await page.press('Escape')
      expect(focused()).toContain(name)
    }
    expect(did(page)).toEqual([])
  })
})

/** The keys that change one where it may be changed. */
const CHANGES = ['Delete', 'Alt+S', 'Alt+E', 'Alt+G', 'Alt+L']
it.each(CHANGES)('one’s own is changed, or a form for it opened, by %s', async (keys) => {
  const page = await show({ [`POST ${AT}/archive`]: REAL.changed })
  const came = () => did(page).length + page.all('main .form-row, main textarea, main input[type=text]').length
  const before = came()
  await page.press(keys)
  expect(came()).toBeGreaterThan(before)
})
describe('personal’s, in a tenant', () => {
  const PERSONAL = `personal:${ID}`
  const mine = { ...project, artifact: { ...project.artifact, id: PERSONAL, name: 'personal:sales' }, links: [] }
  const there = `${LEVEL}/artifacts/${encodeURIComponent(PERSONAL)}`
  it('is read-only: nothing changes it, by a button or a key', async () => {
    const page = await show({ [there]: mine, [`${there}/runs`]: { runs: [], more: false }, [`POST ${there}/visit`]: {} }, PERSONAL)
    expect(page.the('.personal-note', '').textContent).toContain('read-only in acme')
    for (const keys of CHANGES) await page.press(keys)
    expect(page.all('main .form-row, main textarea')).toEqual([])
    expect(page.all('main .tag button')).toEqual([])
    expect((page.the('main select', '') as HTMLSelectElement).disabled).toBe(true)
    expect(did(page)).toEqual([])
    expect(page.draftsAsked).toEqual([]) // nor is there a draft of it here
    expect(page.link('Open in Personal').getAttribute('href')).toBe(`/l/personal/artifacts/${ID}`)
  })
})

it('of a level that is archived offers no change, by a button or a key', async () => {
  const page = await show({ [AT]: project, '/api/start': { ...REAL.start, levels: [level('acme', 2, 'blue', { status: 'archived', current: true })] } })
  for (const keys of CHANGES) await page.press(keys)
  expect(page.all('main .form-row, main textarea, main .tag button, main .link button')).toEqual([])
  expect((page.the('main select', '') as HTMLSelectElement).disabled).toBe(true)
  for (const name of ['Add link', 'Supersede…', 'Archive', 'Edit', 'Tag']) {
    expect(page.button(name).getAttribute('aria-disabled')).toBe('true')
    expect(page.button(name).textContent).toContain('acme is archived')
  }
  expect(did(page)).toEqual([])
  expect(page.button('Copy link').getAttribute('aria-disabled')).toBeNull() // that changes nothing
})

it.each([['lake_table', 'lake table', 'lakes'], ['pipeline', 'pipeline', 'pipelines'], ['project', 'project', 'projects'], ['runtime', 'runtime', 'runtimes']])('of a %s opens the page of its name, and none once it is archived', async (type, said, path) => {
  const one = (status: string) => ({ [AT]: { ...project, artifact: { ...project.artifact, type, name: 'sales.orders', status } } })
  expect((await show(one('active'))).link(`Open the ${said}`).getAttribute('href')).toBe(`/l/acme/${path}/sales.orders`)
  close()
  expect((await show(one('archived'))).text).not.toContain(`Open the ${said}`)
})
it.each([['lake_table', '/l/acme/lakes/personal%3Akit'], ['project', '/l/personal/projects/kit'], ['runtime', '/l/personal/runtimes/kit']])('of personal’s %s opens where its page is', (type, page) => {
  expect(openIn('acme', { id: 'personal:01A', type, kind: null, name: 'personal:kit', status: 'active' })).toBe(page)
})

describe('of what is not there', () => {
  const UNTIL = '2027-01-25T10:00:00.000+00:00'
  const RESTORE = 'toft storage restore T1'
  const at = (whereabouts: object, more: object = {}, id = ID) => ({
    [AT]: { ...linked, artifact: { ...linked.artifact, id, status: 'archived', ...more }, whereabouts: { until: null, restore: null, ...whereabouts } },
  })
  const trashed = { state: 'trash', until: UNTIL, restore: RESTORE }
  const note = (page: Page) => page.all('main .warnings').map((e) => e.textContent?.replace(/\s+/g, ' ').trim())
  const keyOf = (page: Page, name: string) => page.button(name).getAttribute('aria-disabled')

  it('says that it is in the trash, until when, and leads to where it is restored', async () => {
    const page = await show({ [AT]: REAL.storage.trashed })
    expect(REAL.storage.trashed.whereabouts).toMatchObject({ state: 'trash' })
    expect(note(page)[0]).toMatch(/^In the trash\. It is kept until .*\d.*\. ?Restore it from the trash$/)
    await page.click(page.link('Restore it from the trash'))
    expect(location.pathname + location.search).toBe('/l/acme/storage/trash')
    expect(window.history.state.typed).toEqual({ text: 'old' }) // it is looked for there
  })
  it.each([
    ['scope', 'raw/in', {}, '/l/acme/storage/trash'], ['lake_table', 'sales.orders', {}, '/l/acme/storage/trash'],
    ['document', 'Plan', { module: 'docs' }, `/l/acme/documents/${ID}`], ['library_file', 'a.pdf', { module: 'docs' }, `/l/acme/library/${ID}`],
    ['document', 'Reload', { module: 'docs', kind: 'design' }, `/l/acme/design/${ID}`],
  ])('leads for a %s, %s, to its own place', async (type, name, more, address) => {
    const page = await show(at(trashed, { type, name, ...more }))
    expect(page.the('main .warnings a', '').getAttribute('href')).toBe(address)
  })
  it.each([['archived', 'Unarchive'], ['superseded', 'Make active']])('is made active by no button or key, %s', async (status, name) => {
    const page = await show({ ...changes(`artifacts/${ID}/status`), ...at(trashed, { status }) })
    expect(keyOf(page, name)).toBe('true')
    expect(page.button(name).textContent).toContain('It is in the trash: restore it first')
    await page.press('Alt+W')
    expect(did(page)).toEqual([])
  })
  it('gets no stage either, as that would make it active', async () => {
    const page = await show(at(trashed, { type: 'project', stage: 'building' }))
    expect((page.the('main select', '') as HTMLSelectElement).disabled).toBe(true)
  })
  it('says that its days are over, and that nothing restores it any more', async () => {
    const past = { ...trashed, until: '2020-01-25T10:00:00.000+00:00' }
    const page = await show(at(past))
    expect(note(page)[0]).toContain('Its days there are over: it goes for good when the trash is emptied.')
    expect(page.all('main .warnings a')).toHaveLength(1)
    close()
    const late = await show(at({ ...past, restore: null }))
    expect(note(late)).toEqual(['In the trash. It can’t be restored any more.'])
  })
  it.each([['gone', 'Gone for good.'], ['away', 'Not there any more. Once it is back, the storage module makes this active again.']])('says so of one that is %s', async (state, said) => {
    const page = await show(at({ state }))
    expect(note(page)[0]).toContain(said)
    expect(page.all('main .warnings a')).toEqual([])
    expect(keyOf(page, 'Unarchive')).toBe('true')
  })
  it('of an archived profile, opens what the vault keeps of it', async () => {
    const page = await show(at({ state: 'gone' }, { type: 'profile', module: 'vault', name: 'app' }))
    expect(page.link('Open the profile').getAttribute('href')).toBe(`/l/acme/vault/${ID}`)
    close()
    const scope = await show(at({ state: 'trash' }, { status: 'superseded', type: 'scope', name: 'raw' }))
    expect(scope.text).not.toContain('Open the scope')
  })
  it('of personal’s, sends to Personal', async () => {
    const page = await show(at({ state: 'away' }, {}, `personal:${ID}`))
    expect(note(page)[0]).toContain('Whether it can be restored, its page in Personal says.')
  })
  it('that somebody archived by hand is unarchived as ever', async () => {
    const page = await show({ ...changes(`artifacts/${ID}/status`), ...at({ state: 'there' }) })
    expect(note(page)).toEqual([])
    await page.press('Alt+W')
    expect(did(page)).toEqual([[`artifacts/${ID}/status`, { status: 'active' }]])
  })
})

describe('its stage', () => {
  const unfinished = REAL.starts.page.unfinished
  const aDesign = { ...linked, artifact: { ...linked.artifact, type: 'document', kind: 'design', stage: 'designed' }, unfinished }
  const pick = (page: Page, stage: string) => page.fill('Stage', stage)
  it('says what is still open of a design before it goes ahead, and moves it all the same', async () => {
    const warnings = [...unfinished, { code: 'SEARCH_BEHIND', message: 'the search is behind', hint: null }]
    const page = await show({ [AT]: aDesign, [`POST ${AT}/stage`]: { ...madeBy(RUN), warnings } })
    await pick(page, 'building')
    window.document.querySelector<HTMLElement>('select')?.blur()
    await page.press('Alt+K')
    const said = page.the('dialog', '').textContent
    expect(said).toContain('2 open questions: “Which <b>schema</b>?”, “UTC?”')
    expect(said).toContain('10 lines of its review checklist are open')
    expect(did(page)).toEqual([])
    await later(600)
    await page.press('Escape')
    expect([did(page), page.all('dialog'), focused()?.includes('Move to building')]).toEqual([[], [], true])
    await page.press('Alt+K')
    await later(600)
    page.answers[AT] = { ...aDesign, artifact: { ...aDesign.artifact, stage: 'building' } }
    await page.press('Enter')
    expect(did(page)).toEqual([[`artifacts/${ID}/stage`, { stage: 'building' }]])
    expect(notice(page)).toContain('the search is behind')
    expect(notice(page)).not.toContain('open questions')
    expect(document.activeElement?.tagName).toBe('SELECT') // the button went with the move
  })
  it('asks nothing of a move back, nor of one that has nothing open', async () => {
    const page = await show({ [AT]: aDesign, [`POST ${AT}/stage`]: { ...madeBy(RUN) } })
    await pick(page, 'captured')
    await page.press('Alt+K')
    expect(did(page)).toEqual([[`artifacts/${ID}/stage`, { stage: 'captured' }]])
    close()
    const other = await show({ [AT]: { ...aDesign, unfinished: [] }, [`POST ${AT}/stage`]: { ...madeBy(RUN) } })
    await pick(other, 'building')
    await other.press('Alt+K')
    expect(did(other)).toEqual([[`artifacts/${ID}/stage`, { stage: 'building' }]])
  })
  it('asks about the stage that is picked now', async () => {
    const page = await show({ [AT]: aDesign })
    await pick(page, 'building')
    await page.press('Alt+K')
    await pick(page, 'validated')
    expect(page.all('dialog')).toEqual([])
  })
  const stageOf = async (more: object) => {
    const page = await show({ [AT]: { ...linked, artifact: { ...linked.artifact, stage: null, ...more } } })
    return card(page, 'Details')
  }
  it.each([[{ type: 'project' }], [{ type: 'document', kind: 'idea' }], [{ type: 'document', kind: 'design' }]])('is there for %j', async (of) => {
    expect((await stageOf(of)).querySelector('select')?.value).toBe('')
  })
  it.each([[{ type: 'scope' }], [{ type: 'lake_table' }], [{ type: 'document', kind: 'note' }]])('is none for %j, and it says why', async (of) => {
    const details = await stageOf(of)
    expect(details.querySelector('select')).toBeNull()
    expect(details.textContent).toContain('none: only ideas, designs and projects have a stage')
  })
  it('that another kind was given by the command line is shown', async () => {
    const details = await stageOf({ type: 'scope', stage: 'building' })
    expect(details.textContent).toContain('building')
    expect(details.querySelector('select')).toBeNull()
  })
})

it('copies the link to it, and says when it can’t', async () => {
  const written: string[] = []
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: async (text: string) => void written.push(text) } })
  const page = await show()
  await page.press('Alt+C')
  expect(written).toEqual([`${location.origin}/l/acme/artifacts/${ID}`])
  await settled()
  expect(notice(page)).toContain('Copied the link')
})
