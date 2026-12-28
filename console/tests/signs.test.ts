// What says a state, all in one table: each has its sign, its colour and its word, so that a failed save
// never has the tick of a kept one. The colour is the one that the page's own rules give it.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { Failure } from '../src/api'
import StatusDot from '../src/components/StatusDot.vue'
import type { Keeper, State } from '../src/screens/documents/keeper'
import SaveLine from '../src/screens/documents/SaveLine.vue'
import type { Document } from '../src/screens/documents/shapes'
import WentWord from '../src/screens/projects/WentWord.vue'
import { keptSaid, type ScratchText, type Keeper as TypedKeeper } from '../src/screens/queries/keeper'
import SavedLine from '../src/components/SavedLine.vue'
import { STATUSES } from '../src/status'
import { LIGHT, valueIn } from './coloured'
import { close, counts, later, open, refused } from './page'

const sheet = document.createElement('style')
beforeEach(() => { sheet.textContent = LIGHT; document.head.append(sheet) })
afterEach(() => { close(); sheet.remove(); document.body.replaceChildren() })
function shown(what: Parameters<typeof h>[0], given: object): HTMLElement {
  const place = document.body.appendChild(document.createElement('p'))
  createApp({ render: () => h(what as never, given) }).mount(place)
  return place
}
const NAMES = ['--good', '--bad', '--warn', '--accent', '--dry', '--sign', '--muted', '--warn-ink']
/** The name of what an element is drawn in. */
function drawnIn(el: Element | null, what: 'background' | 'stroke' | 'color'): string {
  if (!el) return 'nothing'
  const style = getComputedStyle(el)
  const is = what === 'background' ? style.backgroundColor || style.background : style.getPropertyValue(what)
  return NAMES.find((name) => valueIn('light', name) === is) ?? is
}
const SHAPES = { tick: 'M5 13', pen: 'M4 20', warning: 'M12 4l9' }
/** The sign, its colour, and all that is said. */
function lineOf(place: Element | null): [sign: string, colour: string, said: string] {
  const icon = place?.querySelector('.icon') ?? null
  const path = icon?.querySelector('path')?.getAttribute('d') ?? ''
  const sign = Object.entries(SHAPES).find(([, begins]) => path.startsWith(begins))?.[0] ?? (icon ? path : 'none')
  return [sign, drawnIn(icon, 'stroke'), place?.textContent?.trim() ?? '']
}

describe('a run’s dot', () => {
  it.each([
    ['running', '--accent', 'running'], ['success', '--good', 'succeeded'], ['failed', '--bad', 'failed'], ['partial', '--warn', 'partial'],
    ['interrupted', '--warn', 'interrupted'], ['dry_run', '--dry', 'dry run'], ['cancelled', '--sign', 'cancelled'], ['a later toft’s', '--sign', 'a later toft’s'],
  ])('of one that is %s is %s, and says it', (status, colour, word) => {
    const place = shown(StatusDot, { status })
    expect([drawnIn(place.querySelector('.dot'), 'background'), place.textContent]).toEqual([colour, word])
  })
  it('is there for each status that there is', () => { expect(STATUSES).toHaveLength(7) })
  it('of a project’s last test is good or bad as the word beside it', () => {
    const went = (passed: boolean) => {
      const place = shown(WentWord, { went: { passed } })
      return [drawnIn(place.querySelector('.dot'), 'background'), place.textContent]
    }
    expect([went(true), went(false)]).toEqual([['--good', 'passed'], ['--bad', 'failed']])
  })
  it('in the header is lit while something runs, and not when nobody knows', async () => {
    let answer: unknown = counts(2)
    const page = await open('/l/acme/runs', { '/api/levels/acme/runs/counts': () => answer })
    document.head.append(sheet) // it opened with a head of its own
    const said = () => { const link = page.link('in acme'); return [drawnIn(link.querySelector('.dot'), 'background'), link.textContent?.trim()] }
    expect(said()).toEqual(['--accent', '2 running in acme'])
    answer = counts(0)
    await later(5000)
    expect(said()).toEqual(['--sign', 'Nothing running in acme'])
    answer = counts(1)
    await later(5000)
    expect(said()).toEqual(['--accent', '1 running in acme'])
    page.answers['/api/levels/acme/runs/counts'] = refused(500, 'BROKEN', 'why', 'so')
    await later(5000)
    const link = page.link('acme does not say what runs')
    expect(drawnIn(link.querySelector('.dot'), 'background')).toBe('--sign')
  })
})

describe('whether what was typed is kept', () => {
  beforeEach(() => { vi.useFakeTimers({ now: new Date('2026-12-24T12:00:00') }) })
  afterEach(() => { vi.useRealTimers() })
  const at = new Date('2026-12-24T09:58:07').getTime()
  const KEPT: State = { id: 'D', ended: false, elsewhere: false, phase: 'kept', failure: null, stuck: false, untaken: false, apart: null, keptAt: at, renames: 0, carries: 0, carriesSince: 0, latest: 3, draft: false }
  const failure = new Failure({ code: 'BROKEN', message: 'its disk is full', hint: 'Make room.' })
  const document_ = (state: Partial<State>, more: object = {}, is: object = {}) => lineOf(shown(SaveLine, {
    keeper: { state: { ...KEPT, ...state } } as Keeper, document: { draft: false, draft_at: null, ...is } as Document, readOnly: false, elsewhere: false, ...more,
  }))
  it('a document', () => {
    expect([
      document_({}), document_({ draft: true }), document_({ keptAt: null }), document_({ keptAt: null }, {}, { draft: true, draft_at: new Date(at).toISOString() }), document_({}, { elsewhere: true }),
      document_({ phase: 'typing' }), document_({ phase: 'sending' }),
    ]).toEqual([
      ['tick', '--good', 'Saved today 09:58 · it is version 3'], ['tick', '--good', 'Saved today 09:58 · a version is kept when you pause'],
      ['tick', '--good', 'Version 3 · it is saved as you type'], ['tick', '--good', 'A draft of today 09:58, in no version yet'], ['tick', '--good', 'Changed elsewhere, and shown here as it is now'],
      ['pen', '--warn', 'Typing: it is saved in a moment'], ['pen', '--warn', 'Saving…'],
    ])
    const bad = [
      document_({ phase: 'failing', failure }), document_({ phase: 'failing', failure: new Failure({ code: 'CONSOLE_STOPPED', message: 'x', hint: null }) }),
      document_({ phase: 'apart' }), document_({ phase: 'apart', failure }), document_({ untaken: true }), document_({ failure }),
    ]
    expect(bad.map(([sign, colour]) => [sign, colour])).toEqual(bad.map(() => ['warning', '--bad']))
    expect(bad.map(([, , said]) => said)).toEqual([
      'Not saved yet: what you typed is only on this page', 'The console does not answer: what you typed is only on this page', 'Not in the document: it was changed elsewhere',
      'Not saved yet: what you typed last is only on this page', expect.stringMatching(/\w/), 'Saved as a draft, but in no version: its disk is full',
    ])
  })
  it('the SQL of Scratch', () => {
    type Its = TypedKeeper<ScratchText>['state']
    const line = (state: Partial<Its>, isFixed = false, hasText = true) => {
      const [look, text] = keptSaid({ phase: 'kept', isPartly: false, keptAt: at, ...state } as Its, isFixed, hasText)
      return lineOf(shown(SavedLine, { look, text }))
    }
    expect([line({}), line({ keptAt: null }), line({}, false, false), line({ phase: 'typing' }), line({ phase: 'sending' })]).toEqual([
      ['tick', '--good', 'Kept, today 09:58'], ['tick', '--good', 'Kept as you type'], ['tick', '--good', 'Kept as you type'], ['pen', '--warn', 'Typing…'], ['pen', '--warn', 'Typing…'],
    ])
    expect([line({}, true), line({ phase: 'apart' }), line({ phase: 'failing' }), line({ phase: 'failing', isPartly: true })]).toEqual([
      ['warning', '--bad', 'Not kept'], ['warning', '--bad', 'Not kept'], ['warning', '--bad', 'Not kept'], ['warning', '--bad', 'Not all of it is kept'],
    ])
  })
  it('is one sentence beside its sign, so that a moment in it stands and is copied within it', async () => {
    const line = shown(SavedLine, { look: 'good', text: 'Kept' }).firstElementChild
    await nextTick()
    expect([...line?.children ?? []].map((one) => [one.tagName.toLowerCase(), one.textContent])).toEqual([['svg', ''], ['span', 'Kept']])
  })
})

it('words that say how something went have the colour of it', () => {
  const colour = (name: string) => {
    const place = document.body.appendChild(document.createElement('p'))
    place.className = name
    return drawnIn(place, 'color')
  }
  expect(['went-failed', 'went-broke', 'went-warned', 'went-quiet', 'went-skipped', 'went-waiting', 'pill is-failed', 'pill is-success'].map(colour))
    .toEqual(['--bad', '--bad', '--warn-ink', '--muted', '--muted', '--muted', '--bad', valueIn('light', '--good-ink')])
})
