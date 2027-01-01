// Screen 31: pick what you wrote, see what a dry run finds, change a copy or leave it out, and
// confirm once nothing is open.
import { afterEach, describe, expect, it } from 'vitest'
import type { Call, Copy, Finding, Past, Thing } from '../src/screens/promote/shapes'
import { promoteOf } from '../src/screens/promote/store'
import { REAL } from './answers'
import { type Answers, type Asked, close, focused, later, open, refused, START, settled, type ShownPage } from './page'

afterEach(close)
const AT = '/api/levels/acme/promote'
const COVER = '‹password, covered›'
const WORD = 'KOBOLT'

interface Original { thing: Thing; parts: Record<string, string>; notes?: string[] }
const thing = (id: string, name: string, more: Partial<Thing> = {}): Thing =>
  ({ id, type: 'document', kind: 'design', name, description: null, updated_at: '2026-12-20T14:00:00Z', ...more })
const RULES: Original = {
  thing: thing('D1', 'Order rules', { description: 'How they are kept' }),
  parts: { text: `# Rules\nAsk ${WORD}-ops first.\npassword: ${COVER}\nThen ${WORD}-ops again.\n` },
  notes: ['1 link to acme’s own things becomes plain text.'],
}
const QUERY: Original = { thing: thing('Q1', 'orders_daily', { type: 'query', kind: null }), parts: { SQL: 'SELECT 1\n' } }
const PROJECT: Original = {
  thing: thing('P1', 'loader', { type: 'project', kind: 'python' }),
  parts: { 'src/load.py': `HOST = "${WORD.toLowerCase()}"\nprint("${WORD}")\n`, 'README.md': 'Loads it.\n', 'file names': 'src/load.py\nREADME.md\n' },
}

/** A server that scans what it is sent: it finds `KOBOLT` in it, and covers what is after `password:`. */
function server(originals = [RULES, QUERY, PROJECT]) {
  const world = {
    taken: ['orders_taken'], past: [] as Past[], words: 3, status: 'active',
    /** What the next promote says instead of copying. */
    fails: null as Partial<Call> | null,
    /** Whether a call goes on until `end`. */
    slow: false,
    end() { for (const call of calls.values()) call.ended = true; world.slow = false },
    originals,
  }
  const calls = new Map<string, Call>()
  const findingsIn = (part: string, text: string): Finding[] =>
    [...text.matchAll(new RegExp(`(${WORD})[-\\w]*|${COVER}`, 'g'))].map((m) => ({
      part, kind: m[1] ? 'word' : 'credential', line: text.slice(0, m.index).split('\n').length,
      start: m.index, end: m.index + (m[1] ?? m[0]).length, first: m.index, last: m.index + m[0].length,
    }))
  function scan(body: { items: string[]; copies: Record<string, { name?: string; parts?: Record<string, string>; leave_out?: boolean }> }): Copy[] {
    return body.items.map((id) => {
      const { thing: of, parts, notes = [] } = world.originals.find((one) => one.thing.id === id) as Original
      const mine = body.copies[id] ?? {}
      const texts = Object.entries({ ...parts, ...mine.parts }).map(([name, text]): [string, string] =>
        [name, text.replace(/(password: )(?!‹|<).+/g, `$1${COVER}`)])
      const findings = texts.flatMap(([part, text]) => findingsIn(part, text))
      const name = mine.name ?? of.name
      return {
        id, type: of.type, kind: of.kind, original: of.name, name, problem: null, leave_out: !!mine.leave_out, seen: `seen-${id}`,
        name_problem: world.taken.includes(name) ? `Personal has a ${of.type} of this name already. Give the copy another one.` : null,
        count: findings.length, findings, notes,
        parts: texts.map(([part, text]) => ({ name: part, text, length: text.length, findings: findings.filter((one) => one.part === part).length })),
      }
    })
  }
  const start = (call: Partial<Call>) => {
    const id = `C${calls.size}`
    calls.set(id, { ended: !world.slow, run_id: `RUN-${id}`, copied: 0, made: [], copies: [], errors: [], warnings: [], ...call })
    return { started: id }
  }
  const answers: Answers = {
    '/api/start': () => ({ ...START, levels: START.levels.map((level) => (level.name === 'acme' ? { ...level, status: world.status } : level)) }),
    [AT]: ({ query }: Asked) => {
      const found = world.originals.map((one) => one.thing).filter(({ name }) => name.toLowerCase().includes((query.text ?? '').toLowerCase()))
      const types = { document: 'documents', query: 'queries', pipeline: 'pipelines', preset: 'presets', project: 'projects' }
      return {
        things: found.filter(({ type }) => !query.type || type === query.type).slice(0, 50), words: world.words,
        counts: Object.entries(types).map(([type, many]) => ({ type, many, things: found.filter((one) => one.type === type).length })),
      }
    },
    [`${AT}/before`]: () => ({ copies: world.past, more: false }),
    [`POST ${AT}/scan`]: ({ body }: Asked) => start({ copies: scan(body as Parameters<typeof scan>[0]) }),
    [`POST ${AT}/copy`]: ({ body }: Asked) => {
      if (world.fails) return start(world.fails)
      const copies = scan(body as Parameters<typeof scan>[0]).filter((copy) => !copy.leave_out)
      return start({ copied: copies.length, made: copies.map(({ id, name }) => ({ id, copy: `personal:NEW-${id}`, name })) })
    },
    ...Object.fromEntries(Array.from({ length: 20 }, (_, at) => [`${AT}/calls/C${at}`, () => calls.get(`C${at}`) as Call])),
  }
  return { world, answers }
}
const lastOf = (page: ShownPage, what: 'scan' | 'copy') => page.of(`/promote/${what}`, 'POST').at(-1)?.body as { items: string[]; copies: Record<string, Record<string, unknown>> }
const tick = async (page: ShownPage, ...names: string[]) => {
  for (const name of names) await page.click(page.the('.written label', name))
}
/** Pick these and scan them. */
async function look(page: ShownPage, ...names: string[]) {
  await tick(page, ...names)
  await page.press('Alt+S')
  await later(300)
}
const verdict = (page: ShownPage) => page.the('.verdict', '').textContent?.replace(/\s+/g, ' ').trim() ?? ''
const confirmButton = (page: ShownPage) => page.the('.verdict button', 'Confirm')
const things = (page: ShownPage) => page.all('.button.thing').map((one) => one.textContent?.replace(/\s+/g, ' ').replace(/ ?Enter$/, '').trim())
const findings = (page: ShownPage) => page.all('.found tbody tr')
const type = async (input: Element | null, text: string) => {
  (input as HTMLInputElement).value = text
  input?.dispatchEvent(new Event('input', { bubbles: true }))
  await settled()
}
const copyLines = (page: ShownPage) => page.all('.code-line').map((line) => line.textContent)
/** Put `text` in place of the finding in row `at`, with Enter. */
async function put(page: ShownPage, at: number, text: string) {
  const input = findings(page)[at]?.querySelector('input') as HTMLInputElement
  await type(input, text)
  input.focus()
  await page.press('Enter', input)
}

describe('what the owner wrote', () => {
  it('is listed with its type and its last change, and read without a run', async () => {
    const page = await open('/l/acme/promote', server().answers)
    expect(page.all('.written tbody tr').map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^Order rulesHow they are keptdocument · design2\d Dec/), expect.stringMatching(/^orders_dailyquery/), expect.stringMatching(/^loaderproject/),
    ])
    expect(page.all('.choice').map((one) => one.textContent?.replace(/\s+/g, ' ').trim())).toEqual(
      ['All3', 'Documents1', 'Queries1', 'Pipelines0', 'Presets0', 'Projects1'])
    expect(page.text).toContain('Lake tables, files in scopes, a project’s inputs and outputs, and runs are data: they never leave acme.')
    await later(40_000)
    expect(page.asked.filter(({ method }) => method !== 'GET').map(({ path }) => path)).toEqual(['/api/levels/acme/pages/visit']) // that it was open, which is no run
    expect(page.of('/promote').length).toBeGreaterThan(2)
    expect(page.of('/promote/before')).toHaveLength(1)
  })
  it('is found by name and by type, and what was picked stays so', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await tick(page, 'Order rules')
    await page.type('Find what you wrote', 'load')
    expect(page.all('.written tbody tr')).toHaveLength(1)
    expect(page.text).toContain('1 match.')
    await tick(page, 'loader')
    await page.type('Find what you wrote', 'nothing')
    expect(page.text).toContain('Nothing you wrote in acme matches “nothing”')
    await page.press('Alt+X')
    expect(page.the('.pick-bar', '').textContent).toMatch(/2 things picked\s+Order rules, loader/)
    expect(page.all('.written tr.picked')).toHaveLength(2)
    await page.press('Alt+C')
    expect(page.text).toContain('Nothing picked yet.')
    expect(page.button('Scan them').getAttribute('aria-disabled')).toBe('true')
    await page.press('Alt+S')
    expect(page.of('/promote/scan', 'POST')).toEqual([])
  })
  it('is picked with ↓ and Space right after its name was typed, and nothing that the name leaves out', async () => {
    const { answers } = server()
    const list = answers[AT] as (asked: Asked) => unknown
    const page = await open('/l/acme/promote', { ...answers, [AT]: async (asked: Asked) => { await new Promise((ok) => setTimeout(ok, 200)); return list(asked) } })
    await later(300)
    await page.fill('Find what you wrote', 'load')
    await page.press('ArrowDown')
    expect(document.activeElement).toBe(page.the('input[type=search]', 'Find what you wrote'))
    await later(1000)
    await page.click(document.activeElement as HTMLElement) // as Space does on a box
    expect(page.the('.pick-bar', '').textContent).toMatch(/1 thing picked\s+loader/)
  })
  it('says how many there are when not all show', async () => {
    const many = Array.from({ length: 60 }, (_, at): Original => ({ thing: thing(`D${at}`, `Doc ${at}`), parts: { text: 'x' } }))
    const page = await open('/l/acme/promote', server(many).answers)
    expect(page.text).toContain('The 50 last changed of 60. Find the others by name.')
  })
  it('of an archived tenant without a word list says both, with the way to the list', async () => {
    const { world, answers } = server()
    world.status = 'archived'
    world.words = 0
    const page = await open('/l/acme/promote', answers)
    expect(page.text).toContain('acme is archived, and you can still promote from it.')
    expect(page.text).toContain('acme has no words to look for yet.')
    expect(page.link('Open its word list').getAttribute('href')).toBe('/l/acme/tenants/acme')
  })
  it('of a tenant with nothing in it says so', async () => {
    const page = await open('/l/acme/promote', server([]).answers)
    expect(page.text).toContain('Nothing you wrote in acme yet')
  })
  it('shows below it what was promoted before, also what is gone since', async () => {
    const { world, answers } = server()
    world.past = [
      { id: 'personal:N1', type: 'query', name: 'personal:orders', status: 'active', kind: null, made_at: '2026-12-20T09:00:00Z', run_id: 'RUN-1' },
      { id: 'personal:N0', type: 'query', name: 'personal:refunds', status: 'archived', kind: null, made_at: '2026-12-20T09:00:00Z', run_id: 'RUN-1' },
      { id: 'personal:N2', type: null, name: null, status: 'missing', kind: null, made_at: '2026-12-19T09:00:00Z', run_id: 'RUN-1' },
    ]
    const page = await open('/l/acme/promote', answers)
    expect(page.link('personal:orders').getAttribute('href')).toBe('/l/acme/queries/personal%3Aorders')
    expect(page.link('personal:refunds').getAttribute('href')).toBe('/l/acme/artifacts/personal%3AN0') // another may have its name
    expect(page.the('.past tr', 'personal:N2').textContent).toContain('gone since')
    expect(page.the('.past tr', 'personal:orders').querySelector('a[href="/l/acme/runs/RUN-1"]')).not.toBeNull()
    await page.type('Find what you wrote', 'x')
    expect(page.all('.past')).toEqual([])
  })
})

describe('a dry run', () => {
  it('says what is open, and offers no confirm until nothing is', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules', 'orders_daily')
    expect(lastOf(page, 'scan')).toMatchObject({ items: ['D1', 'Q1'], copies: {} })
    expect(page.the('h1', '').textContent).toBe('Dry run: nothing is copied yet')
    expect(verdict(page)).toContain('3 findings open1 of 2 says something that is acme’s. You can confirm once no finding is open')
    expect(things(page)).toEqual(['Order rulesdocument · design 3 findings', 'orders_dailyquery clean'])
    expect(confirmButton(page).getAttribute('aria-disabled')).toBe('true')
    await page.press('Ctrl+Enter')
    expect(page.of('/promote/copy', 'POST')).toEqual([])
    expect(page.link('open it').getAttribute('href')).toBe('/l/acme/runs/RUN-C0')
    expect(page.text).toContain('1 link to acme’s own things becomes plain text.')
  })
  it('shows each finding with its line and what matched, and a credential by its kind alone', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    const [word, credential] = findings(page).map((row) => row.textContent?.replace(/\s+/g, ' '))
    expect(word).toContain('word on the list')
    expect(word).toContain('KOBOLT-ops')
    expect(findings(page)[0]?.querySelector('.hit')?.textContent).toBe(WORD)
    expect(credential).toContain('a password; its text is not shown, here or anywhere')
    expect(findings(page)[1]?.querySelector('input')?.placeholder).toBe('<from the vault>')
    expect(copyLines(page)).toEqual(['1# Rules', '2Ask KOBOLT-ops first.', `3password: ${COVER}`, '4Then KOBOLT-ops again.'])
    expect(page.all('.code-line.found')).toHaveLength(3)
    await page.click(page.the('.found button', 'Show line 4'))
    expect((document.activeElement as HTMLElement).dataset.line).toBe('4')
  })
  it('puts another word in every place, can take that back, and wants another scan', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    await put(page, 0, '')
    expect(page.text).toContain('Type what to put in its place first')
    await put(page, 0, 'the team')
    expect(page.text).toContain('Replaced in 2 places of the copy. Scan again to see what is left')
    expect(copyLines(page)[1]).toBe('2Ask the team first.')
    expect(verdict(page)).toContain('scan again1 copy changed since the last scan.')
    expect(things(page)).toEqual(['Order rulesdocument · design changed: scan again'])
    expect(findings(page).map((row) => row.classList.contains('is-past'))).toEqual([true, false, true])
    expect(page.the('.card-head', 'at the last scan').textContent).toContain('3 findings at the last scan')
    await page.click(page.the('.notice button', 'Undo'))
    expect(copyLines(page)[1]).toBe('2Ask KOBOLT-ops first.')
    expect(verdict(page)).toContain('3 findings open')
  })
  it('takes no change back once the copy was changed after it', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    await put(page, 0, 'the team')
    await type(page.the('.name-field', ''), 'Rules')
    await page.click(page.the('.notice button', 'Undo'))
    expect(page.text).toContain("It can't be undone any more: the copy was changed since")
    expect(copyLines(page)[1]).toBe('2Ask the team first.')
    expect((page.the('.name-field', '') as HTMLInputElement).value).toBe('Rules')
  })
  it('brings back no text that was left out once the copy was changed again', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules', 'orders_daily')
    const typed = async (text: string) => {
      await page.press('Alt+E')
      await type(document.activeElement, text)
    }
    await typed('# One\n')
    await page.press('Escape')
    expect(page.text).toContain('What you typed was left out')
    await typed('# Two\n')
    await page.click(page.the('.button.thing', 'orders_daily')) // what was typed is kept, and no notice says so
    await page.click(page.the('.notice button', 'Undo'))
    expect(page.text).toContain("It can't be undone any more: the copy was changed since")
    await page.click(page.the('.button.thing', 'Order rules'))
    expect(copyLines(page)).toContain('1# Two')
  })
  it('shows what a note holds that would act on the page', async () => {
    const page = await open('/l/acme/promote', server([{ ...RULES, notes: ['1 file stays: a\u202egnp.sql, no text'] }]).answers)
    await look(page, 'Order rules')
    expect(page.text).toContain('1 file stays: a⟨202E⟩gnp.sql, no text')
  })
  it('is made again of the copies as they are, until they can be confirmed', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    await put(page, 0, 'the team')
    await put(page, 1, '<from the vault>')
    await page.press('Alt+S')
    await later(300)
    expect(lastOf(page, 'scan').copies.D1).toEqual({
      seen: 'seen-D1', parts: { text: '# Rules\nAsk the team first.\npassword: <from the vault>\nThen the team again.\n' },
    })
    expect(page.text).toContain('Scanned again: no finding is open')
    expect(verdict(page)).toContain('no finding open1 thing can be copied to Personal.')
    expect(verdict(page)).toContain('read each copy once')
    expect(things(page)).toEqual(['Order rulesdocument · design clean, changed'])
    expect(page.all('.found')).toEqual([])
    expect(page.the('.verdict button', 'Confirm: copy 1 thing').getAttribute('aria-disabled')).toBeNull()
  })
  it('lets the owner change the text itself, and shows what they changed', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    expect(page.button('Nothing changed yet')).toBeTruthy()
    await page.press('Alt+E')
    const box = document.activeElement as HTMLTextAreaElement
    expect(box.tagName).toBe('TEXTAREA')
    expect(page.text).toContain('the original holds a credential. toft never sends it to this page.')
    await type(box, '# Rules\nNone.\n')
    expect(confirmButton(page).getAttribute('aria-disabled')).toBe('true')
    await page.press('Ctrl+Enter', box)
    expect(focused()).toContain('Edit the copy')
    expect(page.text).toContain('The copy of Order rules is changed. Scan again to see what is left')
    await page.click(page.button('What you changed'))
    expect(page.text).toContain('1 line added, 3 removed. What was removed is the original in acme.')
    expect(copyLines(page)).toEqual(['2− removed: Ask KOBOLT-ops first.', `3− removed: password: ${COVER}`, '4− removed: Then KOBOLT-ops again.', '2+ added: None.'])
  })
  it('gives back a text whose change was cancelled', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    await page.press('Alt+E')
    await page.press('Escape')
    expect(page.all('.notice')).toEqual([])
    await page.press('Alt+E')
    await type(document.activeElement, 'mine')
    await page.press('Escape')
    expect(copyLines(page)).toHaveLength(4)
    expect(verdict(page)).toContain('3 findings open')
    await page.click(page.the('.notice button', 'Undo'))
    expect((page.the('textarea', '') as HTMLTextAreaElement).value).toBe('mine')
  })
  it('keeps the text that is typed when a scan starts, another copy shows, or the page is left', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules', 'orders_daily')
    await page.press('Alt+E')
    await type(document.activeElement, 'one')
    await page.click(page.the('.button.thing', 'orders_daily'))
    await page.click(page.the('.button.thing', 'Order rules'))
    expect(copyLines(page)).toEqual(['1one'])
    await page.press('Alt+E')
    await type(document.activeElement, 'two')
    await page.press('Alt+S')
    await later(300)
    expect(lastOf(page, 'scan').copies.D1?.parts).toEqual({ text: 'two' })
    await page.press('Alt+E')
    await type(document.activeElement, 'three')
    await page.click(page.link('Runs and jobs'))
    await page.press('Alt+ArrowLeft')
    await later(300)
    expect((page.the('textarea', '') as HTMLTextAreaElement).value).toBe('three')
  })
  it('keeps what is typed while it is made, and says that it is to be made again', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/promote', answers)
    await look(page, 'Order rules')
    await put(page, 0, 'them')
    world.slow = true
    await page.press('Alt+S')
    await later(300)
    expect(page.the('.verdict button', 'Scanning…').getAttribute('aria-disabled')).toBe('true')
    await page.press('Alt+S')
    await put(page, 1, '<from the vault>')
    world.end()
    await later(5000)
    expect(page.of('/promote/scan', 'POST')).toHaveLength(2)
    expect(copyLines(page)[2]).toBe('3password: <from the vault>')
    expect(verdict(page)).toContain('1 copy changed since the last scan.')
  })
  it('never shows a credential that the owner typed once it was scanned', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'orders_daily')
    await page.press('Alt+E')
    await type(document.activeElement, 'password: Vq9-made-up\n')
    await page.press('Ctrl+Enter')
    await page.press('Alt+S')
    await later(300)
    expect(copyLines(page)).toEqual([`1password: ${COVER}`])
    await page.click(page.button('What you changed'))
    expect(page.shown).not.toContain('Vq9')
    expect(verdict(page)).toContain('1 finding open')
  })
  it('is left out thing by thing, which goes on to the next one to do', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules', 'orders_daily', 'loader')
    expect(page.the('.copy h2', '').textContent).toBe('Order rules')
    page.button('Leave it out').focus()
    await page.press('Alt+L')
    expect(page.the('.copy h2', '').textContent).toBe('loader')
    expect(focused()).toContain('Leave it out')
    expect(page.text).toContain('Left out: Order rules stays in acme')
    expect(things(page)[0]).toContain('left out')
    await page.press('Alt+L')
    expect(verdict(page)).toContain('no finding open1 thing can be copied to Personal.')
    await page.click(page.the('.button.thing', 'Order rules'))
    expect(page.text).toContain('Left out: it stays in acme, and what is in it no longer holds the others up.')
    await page.press('Alt+L')
    expect(verdict(page)).toContain('3 findings open')
    await page.press('Alt+L')
    await page.click(page.the('.button.thing', 'orders_daily'))
    await page.press('Alt+L')
    expect(verdict(page)).toContain('nothing leftEverything is left out.')
    expect(page.the('.verdict button', 'Confirm').getAttribute('aria-disabled')).toBe('true')
  })
  it('leaves the focus somewhere to go on from when what had it is gone', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules', 'loader', 'orders_daily')
    await put(page, 0, 'them')
    await put(page, 1, '<from the vault>')
    await page.press('Alt+S', document.activeElement as Element)
    await later(300)
    expect(findings(page)).toHaveLength(0)
    expect(document.activeElement?.textContent).toContain('1 of 3 says something that is acme’s.')
    await page.click(page.the('.button.thing', 'loader'))
    findings(page)[0]?.querySelector('input')?.focus()
    await page.press('Alt+L', document.activeElement as Element)
    expect(document.activeElement).toBe(page.the('.copy h2', 'loader'))
  })
  it('wants another name where Personal has it already', async () => {
    const page = await open('/l/acme/promote', server([{ thing: thing('Q2', 'orders_taken', { type: 'query' }), parts: { SQL: 'SELECT 1' } }]).answers)
    await look(page, 'orders_taken')
    expect(verdict(page)).toContain('1 name to changeOne copy can’t have the name it has.')
    expect(things(page)[0]).toContain('name to change')
    expect(confirmButton(page).getAttribute('aria-disabled')).toBe('true')
    expect(page.the('.copy [role=alert]', '').textContent).toContain('Personal has a query of this name already.')
    await page.fill('Its name in Personal', '  ')
    expect(page.the('.copy [role=alert]', '').textContent).toBe('It needs a name.')
    await page.fill('Its name in Personal', 'orders_free')
    expect(page.all('.copy [role=alert]')).toEqual([])
    await page.press('Alt+S')
    await later(300)
    expect(lastOf(page, 'scan').copies.Q2).toEqual({ seen: 'seen-Q2', name: 'orders_free' })
    expect(verdict(page)).toContain('no finding open')
  })
  it('has a project a file at a time, the first with a finding first', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'loader')
    expect(page.text).toContain('project · 2 tracked files · last changed')
    const chips = page.all('[aria-label=File] button').map((chip) => chip.textContent?.replace(/\s+/g, ' ').trim())
    expect(chips).toEqual(['src/load.py 1 foundEnter', 'README.md Enter', 'file names Enter'])
    expect(findings(page)[0]?.textContent).toContain('src/load.py:2')
    await page.click(page.the('[aria-label=File] button', 'README.md'))
    expect(copyLines(page)).toEqual(['1Loads it.'])
    await page.click(page.the('.found button', 'Show line'))
    expect(copyLines(page)[1]).toContain(WORD)
  })
  it('lists the files of a large project to pick from, and a long text a stretch at a time', async () => {
    const files = Object.fromEntries(Array.from({ length: 40 }, (_, at) => [`f${at}.txt`, at === 30 ? `${'x\n'.repeat(1000)}${WORD}\n` : 'x\n']))
    const page = await open('/l/acme/promote', server([{ ...PROJECT, parts: files }]).answers)
    await look(page, 'loader')
    expect(page.all('select option')).toHaveLength(40)
    expect((page.the('select', '') as HTMLSelectElement).value).toBe('f30.txt')
    expect(copyLines(page)).toHaveLength(400)
    expect(page.text).toContain('Lines 1 to 400 of 1,001')
    await page.click(page.the('.found button', 'Show line'))
    expect(page.text).toContain('Lines 801 to 1,001 of 1,001')
    expect((document.activeElement as HTMLElement).dataset.line).toBe('1001')
    await page.fill('File', 'f2.txt')
    expect(copyLines(page)).toEqual(['1x'])
  })
  it('that could not be made says why, and which thing the server means', async () => {
    const { world, answers } = server()
    const page = await open('/l/acme/promote', {
      ...answers, [`POST ${AT}/scan`]: () => ({ started: 'BAD' }),
      [`${AT}/calls/BAD`]: { ended: true, run_id: 'R', copied: 0, made: [], copies: [], warnings: [], errors: [{ code: 'NOT_PROMOTED', message: 'item 2 is archived', hint: 'Make it active again.' }] } satisfies Call,
    })
    await look(page, 'Order rules', 'loader')
    expect(page.the('.error', '').textContent).toContain('item 2 is archived')
    expect(page.all('.error li').map((one) => one.textContent?.replace(/\s+/g, ' ').trim())).toEqual([
      expect.stringContaining('document · design Order rules'), expect.stringContaining('project loader')])
    await page.click(page.the('.error li button', 'loader'))
    page.answers[`POST ${AT}/scan`] = answers[`POST ${AT}/scan`] as object
    await page.press('Alt+S')
    await later(300)
    expect(lastOf(page, 'scan').items).toEqual(['D1'])
    expect(world.originals).toHaveLength(3)
    expect(verdict(page)).toContain('3 findings open')
  })
  it('goes on when the console gives no answer for a while', async () => {
    const { answers } = server()
    let down = true
    const page = await open('/l/acme/promote', {
      ...answers, [`${AT}/calls/C0`]: (asked: Asked) => (down ? refused(503, 'LEVEL_BUSY', 'another call of this level still runs', 'Wait.') : (answers[`${AT}/calls/C0`] as (asked: Asked) => object)(asked)),
    })
    await look(page, 'Order rules')
    expect(page.text).toContain('LEVEL_BUSY')
    expect(page.text).toContain('this page asks again by itself')
    down = false
    await later(6000)
    expect(page.text).not.toContain('LEVEL_BUSY')
    expect(verdict(page)).toContain('3 findings open')
  })
  it('gives a command that runs for a text that is too long to show, whatever the thing is called', async () => {
    const { answers } = server()
    const page = await open('/l/acme/promote', {
      ...answers, [`${AT}/calls/C0`]: (asked: Asked) => {
        const call = (answers[`${AT}/calls/C0`] as (asked: Asked) => Call)(asked)
        return { ...call, copies: call.copies.map((copy) => ({ ...copy, parts: copy.parts.map((part) => ({ ...part, text: null, length: 2_000_000 })) })) }
      },
    })
    await look(page, 'Order rules')
    expect(page.text).toContain('2,000,000 characters: too many to show here')
    expect(page.all('code').map((one) => one.textContent)).toContain('toft --tenant acme tenant promote D1 --replace OLD=NEW')
  })
  it('has the console let go of an answer that nobody will ask for, and of no other', async () => {
    const { world, answers } = server()
    const page = await open('/l/acme/promote', { ...answers, [`POST ${AT}/calls/C1/left`]: {} })
    await look(page, 'Order rules')
    window.dispatchEvent(new Event('pagehide'))
    expect(page.of('/left', 'POST')).toEqual([])
    world.slow = true
    await page.press('Alt+S')
    window.dispatchEvent(new Event('pagehide'))
    await settled()
    expect(page.of('/left', 'POST').map(({ path }) => path)).toEqual([`${AT}/calls/C1/left`])
  })
  it('is not there after a reload', async () => {
    const page = await open('/l/acme/promote?step=scan&type=query', server().answers)
    expect(page.the('h1', '').textContent).toBe('Promote')
    expect(window.location.search).toBe('?type=query')
    close()
    const other = await open('/l/acme/promote?step=done', server().answers)
    expect(other.the('h1', '').textContent).toBe('Promote')
  })
  it('has the browser ask before a page with changes goes, and only then', async () => {
    const asks = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    expect(asks()).toBe(false)
    await page.press('Alt+E')
    await type(document.activeElement, 'mine')
    expect(asks()).toBe(true)
    await page.press('Escape')
    expect(asks()).toBe(false)
    await put(page, 0, 'them')
    expect(asks()).toBe(true)
    await page.click(page.link('Runs and jobs'))
    expect(asks()).toBe(true)
  })
  it('stays as it was while something else is looked at, and picks can be added', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    await put(page, 0, 'them')
    await page.click(page.link('Pick others'))
    expect(page.the('.pick-bar', '').textContent).toContain('1 copy changed')
    await tick(page, 'orders_daily')
    await page.press('Alt+S')
    await later(300)
    expect(lastOf(page, 'scan').copies.D1).toHaveProperty('parts')
    expect(things(page)).toHaveLength(2)
    expect(verdict(page)).toContain('1 finding open')
  })
  it('gives the picks back when the changes of a copy went with them', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    await put(page, 0, 'them')
    await page.click(page.link('Pick others'))
    await page.press('Alt+C')
    expect(page.text).toContain('Picked none: 1 changed copy left out')
    await page.click(page.the('.notice button', 'Undo'))
    expect(page.the('.pick-bar', '').textContent).toContain('1 copy changed')
  })
  it('leaves the picks as they are when others were picked since', async () => {
    const page = await open('/l/acme/promote', server().answers)
    await look(page, 'Order rules')
    await put(page, 0, 'them')
    await page.click(page.link('Pick others'))
    await page.press('Alt+C')
    await tick(page, 'orders_daily')
    await page.click(page.the('.notice button', 'Undo'))
    expect(page.text).toContain("It can't be undone any more: others were picked")
    expect(page.the('.pick-bar', '').textContent).not.toContain('copy changed')
  })
})

describe('the copies', () => {
  const ready = async (world = server()) => {
    const page = await open('/l/acme/promote', world.answers)
    await look(page, 'orders_daily', 'Order rules')
    await put(page, 0, 'the team')
    await put(page, 1, '<from the vault>')
    await page.press('Alt+S')
    await later(300)
    return page
  }
  it('are made of what was seen, and shown with where they came from', async () => {
    const page = await ready()
    await page.press('Ctrl+Enter')
    await later(300)
    const sent = lastOf(page, 'copy')
    expect(sent.items).toEqual(['Q1', 'D1'])
    expect(sent.copies.Q1).toEqual({ seen: 'seen-Q1' })
    expect(sent.copies.D1).toMatchObject({ seen: 'seen-D1', parts: { text: expect.stringContaining('the team') as string } })
    expect(page.the('h1', '').textContent).toBe('Promoted 2 things to Personal')
    expect(page.text).toContain('2 copies made in Personal. They have new ids, don’t link back here and don’t name acme.')
    const linksIn = (name: string) => [...page.the('.promoted tbody tr', name).querySelectorAll('a')].map((link) => link.getAttribute('href'))
    expect(linksIn('orders_daily')).toEqual(['/l/acme/queries/personal%3Aorders_daily', '/l/acme/queries/orders_daily'])
    expect(linksIn('Order rules')).toEqual(['/l/acme/design/personal%3ANEW-D1', '/l/acme/design/D1'])
    expect(page.the('.promoted tbody tr', 'Order rules').textContent).toContain('NEW-D1')
    await page.press('Alt+N')
    expect(page.the('h1', '').textContent).toBe('Promote')
    expect(page.text).toContain('Nothing picked yet.')
    expect(page.of('/promote/before')).toHaveLength(2)
    await page.press('Alt+ArrowLeft')
    expect(page.the('h1', '').textContent).toContain('Promoted 2 things')
    await page.press('Alt+O')
    expect(window.location.pathname).toMatch(/^\/l\/acme\/runs\/RUN-/)
  })
  it('that got another name lead to the original by the name it has here', async () => {
    const page = await ready()
    await page.click(page.the('.button.thing', 'orders_daily'))
    await page.fill('Its name in Personal', 'orders_all')
    await page.press('Alt+S')
    await later(300)
    await page.press('Ctrl+Enter')
    await later(300)
    expect([...page.the('.promoted tbody tr', 'orders_all').querySelectorAll('a')].map((link) => link.getAttribute('href'))).toEqual(['/l/acme/queries/personal%3Aorders_all', '/l/acme/queries/orders_daily'])
  })
  it('are made once, however often it is pressed', async () => {
    const world = server()
    const page = await ready(world)
    world.world.slow = true
    await page.press('Ctrl+Enter')
    expect((page.the('.dry-run', '') as HTMLElement).hasAttribute('inert')).toBe(true)
    expect(page.the('.verdict button', 'Copying…').getAttribute('aria-disabled')).toBe('true')
    await page.press('Ctrl+Enter')
    await page.press('Alt+S')
    await page.press('Alt+L')
    world.world.end()
    await later(5000)
    expect([page.of('/promote/copy', 'POST'), page.of('/promote/scan', 'POST')].map((all) => all.length)).toEqual([1, 2])
    expect(page.the('h1', '').textContent).toContain('Promoted 2 things')
  })
  it('are made by no other way while something is open, or a text is typed', async () => {
    const world = server()
    const page = await open('/l/acme/promote', world.answers)
    const promote = promoteOf('acme')
    await look(page, 'Order rules')
    expect(await promote.confirm()).toBeNull() // findings
    await put(page, 0, 'the team')
    await put(page, 1, '<from the vault>')
    expect(await promote.confirm()).toBeNull() // changed since
    world.world.slow = true
    void promote.scan()
    void promote.scan() // from another page of this level
    expect(await promote.confirm()).toBeNull()
    world.world.end()
    await later(5000)
    expect(page.of('/promote/scan', 'POST')).toHaveLength(2)
    promote.edit('D1', 'text')
    expect(await promote.confirm()).toBeNull() // a text that is typed
    expect(page.of('/promote/copy', 'POST')).toEqual([])
  })
  it('may be there when no answer came: it is scanned again first, which says so', async () => {
    const page = await ready()
    page.answers[`POST ${AT}/copy`] = refused(500, 'CONSOLE_FAILED', 'the console failed', 'Try again.')
    await page.press('Ctrl+Enter')
    await later(300)
    expect(page.the('.error', '').textContent).toContain('CONSOLE_FAILED')
    expect(verdict(page)).toContain('2 copies changed since the last scan.')
    expect(confirmButton(page).getAttribute('aria-disabled')).toBe('true')
  })
  it('are not made when something changed since: it is scanned again first', async () => {
    const world = server()
    const page = await ready(world)
    world.world.fails = { errors: [{ code: 'PROMOTE_CHANGED', message: 'nothing is copied: something changed since you looked at it', hint: 'Look again.' }] }
    await page.press('Ctrl+Enter')
    await later(300)
    expect(page.the('.error', '').textContent).toContain('PROMOTE_CHANGED')
    expect(verdict(page)).toContain('2 copies changed since the last scan.')
    expect(confirmButton(page).getAttribute('aria-disabled')).toBe('true')
    await page.press('Alt+S')
    await later(300)
    expect(page.all('.error')).toEqual([])
    expect(verdict(page)).toContain('2 things can be copied')
  })
  it('that were made before one failed are shown, and the other ones are still to do as they were', async () => {
    const world = server()
    const page = await ready(world)
    world.world.fails = {
      copied: 1, made: [{ id: 'Q1', copy: 'personal:NEW-Q1', name: 'orders_daily' }],
      errors: [{ code: 'STORAGE_FULL', message: '1 of 2 copies made: number 2 failed: no space is left', hint: 'Free some.' }],
    }
    await page.press('Ctrl+Enter')
    await later(300)
    expect(page.the('h1', '').textContent).toBe('Promoted 1 thing to Personal')
    expect(page.the('.error', '').textContent).toContain('no space is left')
    world.world.fails = null
    await page.click(page.button('Scan the other one again'))
    await later(300)
    expect(lastOf(page, 'scan')).toMatchObject({ items: ['D1'], copies: { D1: { parts: { text: expect.stringContaining('the team') as string } } } })
    expect(verdict(page)).toContain('1 thing can be copied')
  })
  it('are told by a notice when the page was left meanwhile', async () => {
    const world = server()
    const page = await ready(world)
    world.world.slow = true
    await page.press('Ctrl+Enter')
    await page.click(page.link('Runs and jobs'))
    world.world.end()
    await later(5000)
    expect(page.the('.notice', '').textContent).toContain('Promoted 2 things from acme to Personal')
    await page.click(page.the('.notice button', 'Open the run'))
    expect(window.location.pathname).toBe('/l/acme/runs/RUN-C2')
  })
  it('that failed when nobody was there are told too, with nothing of the changes lost', async () => {
    const world = server()
    const page = await ready(world)
    world.world.fails = { errors: [{ code: 'PROMOTE_CHANGED', message: 'nothing is copied', hint: 'Look again.' }] }
    world.world.slow = true
    await page.press('Ctrl+Enter')
    await page.click(page.link('Runs and jobs'))
    world.world.end()
    await later(5000)
    expect(page.the('.notice', '').textContent).toContain('nothing is copied')
    await page.press('Alt+ArrowLeft')
    expect(copyLines(page).join()).toContain('the team')
  })
})

describe('where nothing starts', () => {
  const COUNTS = { '/api/levels/acme/promote/count': { things: 3 }, '/api/levels/borealis/promote/count': { things: 1 } }
  it.each([['/global/promote', 'Global reads and changes nothing inside a tenant.'], ['/l/personal/promote', 'Personal is where the copies go.']])('%s names the tenants with how much was written there', async (address, said) => {
    const page = await open(address, { ...server().answers, ...COUNTS })
    expect(page.the('h1', '').textContent).toBe('Promote starts in a tenant')
    expect(page.text).toContain(said)
    expect(page.all('.levels a').map((link) => [link.getAttribute('href'), link.textContent])).toEqual([
      ['/l/acme/promote', 'acme3 things you wrote'], ['/l/borealis/promote', 'borealis1 thing you wrote']])
    expect(page.asked.filter(({ path }) => path.startsWith('/api/levels/personal/promote'))).toEqual([])
  })
  it('says which tenant is archived', async () => {
    const { world, answers } = server()
    world.status = 'archived'
    const page = await open('/global/promote', { ...answers, ...COUNTS })
    expect(page.the('.levels a', 'acme').textContent).toBe('acme3 things you wrote · archived')
  })
})

it('shows what the server itself says of a promote', async () => {
  const real = REAL.promote
  const [copy] = real.found.copies as [Copy]
  const call = { found: real.found } as Record<string, Call>
  const page = await open('/l/acme/promote', {
    ...server().answers, [AT]: real.list, [`${AT}/before`]: real.before,
    [`POST ${AT}/scan`]: { started: 'REAL' }, [`POST ${AT}/copy`]: { started: 'REAL' }, [`${AT}/calls/REAL`]: () => call.found as Call,
  })
  expect(page.link('personal:Refunds').getAttribute('href')).toMatch(/^\/l\/acme\/design\/personal%3A/)
  await look(page, 'Refunds at Contoso')
  expect(findings(page).map((row) => [...row.children].slice(0, 3).map((cell) => cell.textContent?.replace(/\s+/g, ' ').trim()))).toEqual([
    ['email address', 'Show line 3Enter', 'ops@ora7.internal'], ['IP address', 'Show line 3Enter', '10.20.30.9'],
    ['hostname', 'Show line 3Enter', 'ora7.corp.internal'], ['word on the list', 'Show line 4Enter', 'Contoso'],
    ['the tenant’s name', 'Show line 4Enter', 'Acme'], ['credential', 'Show line 5Enter', 'a password; its text is not shown, here or anywhere'],
  ])
  expect(page.the('.copy [role=alert]', '').textContent).toBe(copy.name_problem)
  call.found = real.clean
  await page.fill('Its name in Personal', 'Refunds')
  await page.press('Alt+S')
  await later(300)
  expect(copyLines(page)).toEqual(['1# Refunds', '2', '3Ask them.'])
  call.found = real.refused
  await page.press('Ctrl+Enter')
  await later(300)
  expect(page.the('.error', '').textContent).toContain('nothing is copied: 6 findings, 1 name to change in 1 of 1 thing')
  call.found = real.clean
  await page.press('Alt+S')
  await later(300)
  call.found = real.copied
  await page.press('Ctrl+Enter')
  await later(300)
  expect(page.the('.promoted tbody tr', 'Refunds').textContent).toContain('Refunds at Contoso')
})

it('every button of a dry run shows its key, and what is changed is read out', async () => {
  const { world, answers } = server()
  const page = await open('/l/acme/promote', answers)
  const shown = () => { for (const button of page.all('button')) expect(button.querySelector('kbd'), button.textContent ?? '').not.toBeNull() }
  await tick(page, 'Order rules', 'loader')
  shown()
  await page.press('Alt+S')
  await later(300)
  await page.press('Alt+E')
  shown()
  for (const field of page.all('.dry-run :is(input, textarea)')) expect(field.getAttribute('aria-label') ?? (field as HTMLInputElement).labels?.length).toBeTruthy()
  await page.press('Escape')
  await page.press('Alt+L')
  await put(page, 0, 'them')
  await page.press('Alt+S')
  await later(300)
  world.fails = { copied: 1, made: [{ id: 'P1', copy: 'personal:N', name: 'loader' }], errors: [{ code: 'X', message: 'no', hint: 'Look.' }] }
  await page.press('Ctrl+Enter')
  await later(300)
  expect(page.the('h1', '').textContent).toBe('Promoted 1 thing to Personal')
  shown()
})

it('each tenant has a promote of its own, which goes on in no other', async () => {
  const page = await open('/l/acme/promote', { ...server().answers, '/api/levels/borealis/promote': { things: [], counts: [], words: 1 } })
  await tick(page, 'Order rules')
  await page.press('Alt+3')
  expect(page.text).toContain('Nothing picked yet.')
  await page.press('Alt+2')
  expect(page.text).toContain('1 thing picked')
})
