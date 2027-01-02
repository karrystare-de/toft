// What the browser asks the console's address for by itself, without the page's `fetch`: a worker, a
// frame, a picture, a download. None is given its address before the console has proved itself, and
// one that a stranger could have answered is gone before the console is back.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { type Component, createApp } from 'vue'
import { get } from '../src/api'
import ProvenFrame from '../src/components/ProvenFrame.vue'
import { lazily } from '../src/lazy'
import { loadStart } from '../src/levels'
import { saveAgain } from '../src/screens/tools/zips'
import { console_, here, met, nobody, stranger } from './consoles'
import { aZip, saves } from './zipping'

class FakeWorker {
  static all: FakeWorker[] = []
  onmessage: ((event: { data: unknown }) => void) | null = null
  onerror: unknown = null
  asked: { id: number; text: string }[] = []
  ended = false
  constructor() { FakeWorker.all.push(this) }
  postMessage(asked: { id: number; text: string }): void { this.asked.push(asked) }
  terminate(): void { this.ended = true }
}
const last = () => FakeWorker.all.at(-1) as FakeWorker
let draw: typeof import('../src/diagrams/draw')
beforeEach(async () => {
  FakeWorker.all = []
  vi.stubGlobal('Worker', FakeWorker)
  await met()
  draw = await import('../src/diagrams/draw')
})
afterEach(() => { vi.unstubAllGlobals(); document.body.replaceChildren() })
const onItsWay = () => new Promise((ok) => { setTimeout(ok, 20) })
const shows = (part: Component, props = {}) => {
  const app = createApp(part, props)
  app.mount(document.body.appendChild(document.createElement('div')))
  return app
}
const cookies = () => here.came.filter(({ cookie }) => cookie).map(({ path }) => path)
const back = async () => { here.at = console_('acme'); await get('/api/start'); await onItsWay() }

// -- the worker that draws diagrams --------------------------------------------------------------

const still = new AbortController().signal
const AWAY = { passing: true, fault: 'It is drawn once the console answers again. Its text is kept.' }

it('starts no worker at a stranger, and says when the diagram is drawn', async () => {
  here.at = stranger
  expect(await draw.draw('flowchart LR\n a[a password]', still)).toEqual(AWAY)
  expect([FakeWorker.all, cookies()]).toEqual([[], []])
})
it('gives a worker no text before the console has proved itself after it came, and ends one that may be a stranger’s', async () => {
  const drawn = draw.draw('flowchart LR\n a[a password too]', still)
  await vi.waitFor(() => expect(FakeWorker.all).toHaveLength(1))
  expect(here.came.map(({ path, cookie }) => [path, cookie])).toEqual([['/api/start', false]])
  here.at = stranger // it was there already when the worker's file was asked for
  last().onmessage?.({ data: { ready: true } })
  expect(await drawn).toEqual(AWAY)
  expect(last()).toMatchObject({ asked: [], ended: true })
})
it('ends the worker as soon as the console is lost, and begins another one once it is back', async () => {
  const first = draw.draw('one', still)
  await vi.waitFor(() => expect(FakeWorker.all).toHaveLength(1))
  last().onmessage?.({ data: { ready: true } })
  await vi.waitFor(() => expect(last().asked).toHaveLength(1))
  here.at = nobody
  await get('/api/x').catch(() => undefined)
  expect([await first, last().ended]).toEqual([AWAY, true])
  await back()
  const second = draw.draw('two', still)
  await vi.waitFor(() => expect(FakeWorker.all).toHaveLength(2))
  last().onmessage?.({ data: { ready: true } })
  await vi.waitFor(() => expect(last().asked).toMatchObject([{ text: 'two' }]))
  last().onmessage?.({ data: { id: last().asked[0]?.id, drawn: { fault: 'not a diagram' } } })
  expect(await second).toEqual({ fault: 'not a diagram' })
})
it('draws by itself what could not be drawn while the console was away', async () => {
  const { openEditor } = await import('../src/editor/editor')
  const box = document.body.appendChild(document.createElement('div'))
  here.at = stranger
  await get('/api/x').catch(() => undefined) // a worker that was there is gone with the console
  const [had, asks] = [FakeWorker.all.length, here.came.length]
  const editor = openEditor({ box, text: '```mermaid\nflowchart LR\n x --> y\n```\n', name: 'Text', readOnly: false, typed: () => undefined, untaken: () => undefined, follow: () => undefined })
  const said = () => box.shadowRoot?.querySelector('.cm-diagram p')?.textContent
  await vi.waitFor(() => expect(said()).toBe(AWAY.fault))
  await onItsWay()
  expect([FakeWorker.all.length, here.came.slice(asks).filter(({ cookie }) => cookie)]).toEqual([had, []])
  await back()
  await vi.waitFor(() => expect(FakeWorker.all).toHaveLength(had + 1))
  editor.close()
})

// -- a part of the page ----------------------------------------------------------------------------

it('loads no part of the page from a stranger', async () => {
  const load = vi.fn(() => Promise.resolve({ render: () => 'loaded' }))
  here.at = stranger
  const app = shows(lazily(load, 'the part'))
  await onItsWay()
  expect([load.mock.calls.length, cookies()]).toEqual([0, []])
  expect(document.body.textContent).toContain('Not loaded: the part')
  app.unmount()
})

// -- as the page goes ----------------------------------------------------------------------------

it('says which ends were seen here also when it goes before its turn to ask, as at a reload', async () => {
  const { forgetCalls, saw, turn, useFollowing } = await import('../src/following')
  forgetCalls()
  const app = shows({ setup() { useFollowing(() => 'acme', () => undefined, () => () => ({ text: '' })); return () => null } })
  for (let nth = 0; nth < 4; nth += 1) void turn() // others ask first
  saw('S1')
  await new Promise((ok) => { setTimeout(ok, 1600) })
  expect(cookies()).toEqual([])
  const before = here.came.length
  window.dispatchEvent(new Event('pagehide'))
  await onItsWay()
  expect(here.came[before]?.path).toBe('/api/calls/seen') // a page that is gone asks for no proof first
  app.unmount()
  forgetCalls()
})

// -- another tab -----------------------------------------------------------------------------------

it('that says the levels changed has this one ask who is there first, and give nothing away', async () => {
  const { useOtherTabs } = await import('../src/othertabs')
  let hears: (() => Promise<void>) | undefined
  const told: unknown[] = []
  vi.stubGlobal('BroadcastChannel', class {
    set onmessage(now: () => Promise<void>) { hears = now }
    postMessage(said: unknown) { told.push(said) }
    close() { /* it is gone */ }
  })
  const app = shows({ setup() { useOtherTabs(async () => { await loadStart().catch(() => undefined) }); return () => null } })
  here.at = stranger
  await onItsWay()
  vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 1000)
  await hears?.()
  vi.restoreAllMocks()
  expect([here.came.map(({ path }) => path), cookies(), told]).toEqual([['/api/start'], [], []])
  app.unmount()
})

// -- a picture, in a file's page -------------------------------------------------------------------

it('asks a stranger for no picture, and calls none broken that a stranger did not give', async () => {
  const { default: PreviewCard } = await import('../src/screens/library/PreviewCard.vue')
  const file = { id: 'f1', name: 'p.png', title: 'p.png', kind: 'image', type: 'PNG picture', size: '1 KB' }
  const image = () => document.querySelector('img')
  here.at = stranger
  const app = shows(PreviewCard, { level: 'acme', file, wide: false })
  await onItsWay()
  expect([image(), cookies()]).toEqual([null, []])
  await back()
  await vi.waitFor(() => expect(image()?.getAttribute('src')).toBe('/api/levels/acme/library/f1/file'))
  here.at = stranger // and one was there as it was asked for: its answer is no picture
  image()?.dispatchEvent(new Event('error'))
  await vi.waitFor(() => expect(image()).toBeNull())
  expect(document.body.textContent).not.toContain('can’t draw')
  await back()
  await vi.waitFor(() => expect(image()).not.toBeNull())
  image()?.dispatchEvent(new Event('error')) // the console's own answer
  await vi.waitFor(() => expect(document.body.textContent).toContain('can’t draw this picture'))
  app.unmount()
})

// -- a frame --------------------------------------------------------------------------------------

const framed = () => shows(ProvenFrame, { address: '/pdf/acme/f1', class: 'pdf' })
const frame = () => document.querySelector('iframe')
const theFrame = () => vi.waitFor(() => { const one = frame(); if (!one) throw new Error('no frame'); return one })

it('shows no frame of a stranger, and the console’s own once it is there', async () => {
  here.at = stranger
  const shown = framed()
  await onItsWay()
  expect(frame()).toBeNull()
  await back()
  const one = await theFrame()
  expect([one.getAttribute('src'), one.className]).toEqual(['/pdf/acme/f1', 'pdf'])
  shown.unmount()
})
it('takes a frame away that a stranger could have filled, and has it asked for anew', async () => {
  const shown = framed()
  const was = await theFrame()
  here.at = stranger // it answered what the frame asked for
  was.dispatchEvent(new Event('load'))
  await vi.waitFor(() => expect(frame()).toBeNull())
  await back()
  expect(await theFrame()).not.toBe(was)
  shown.unmount()
})
it('asks anew for a frame that was on its way when the console was lost: it may be a stranger’s, though the console is back before it loads', async () => {
  const shown = framed()
  const was = await theFrame()
  here.at = stranger
  await get('/api/x').catch(() => undefined)
  await back()
  was.dispatchEvent(new Event('load'))
  await onItsWay()
  expect(await theFrame()).not.toBe(was)
  shown.unmount()
})
it('leaves the console’s own where it is while the console is away: what is open in it is not lost', async () => {
  const shown = framed()
  const was = await theFrame()
  was.dispatchEvent(new Event('load'))
  await onItsWay()
  here.at = nobody
  await get('/api/x').catch(() => undefined)
  await onItsWay()
  expect(frame()).toBe(was)
  await back()
  expect(frame()).toBe(was)
  shown.unmount()
})
it.each(['is known to be away', 'was there a moment ago'])('takes the console’s own away as well once it loads anew from a stranger: the console %s', async (known) => {
  const shown = framed()
  const was = await theFrame()
  was.dispatchEvent(new Event('load'))
  await onItsWay()
  here.at = stranger
  if (known === 'is known to be away') await get('/api/x').catch(() => undefined)
  was.dispatchEvent(new Event('load'))
  await vi.waitFor(() => expect(frame()).toBeNull())
  await onItsWay()
  expect(frame()).toBeNull() // and none is asked for before the console is back
  await back()
  expect(await theFrame()).not.toBe(was)
  shown.unmount()
})

// -- a download ----------------------------------------------------------------------------------

it('sends the browser for a kit’s zip only once the console has proved itself, after it said that the zip is there', async () => {
  const got = saves()
  const real = here.at
  here.at = (came) => (came.path.includes('/zips/') ? real(came) : stranger(came))
  await saveAgain('acme', aZip(), () => undefined)
  expect(got).toEqual([])
  await back()
  await saveAgain('acme', aZip(), () => undefined)
  expect(got).toEqual([['/api/levels/acme/zips/Z-csvdoctor-box-windows/file', 'csvdoctor-box-windows.zip']])
})
