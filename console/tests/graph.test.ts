// The graph: where things go and what stands out, by themselves; its drawing, with the real
// Cytoscape.js; and screen 13 and an artifact's own graph as a person has them.
import type { Core } from 'cytoscape'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Failure } from '../src/api'
import { valueOf } from '../src/colours'
import { place, type Point } from '../src/graph/layout'
import { litOf } from '../src/graph/lit'
import { giveNames, takeLooks, valueIn } from './coloured'
import { besideName, colourOf, isRound, lineOf, nameOf, sizeOf, tipOf, WIDEST } from '../src/graph/look'
import { directionOf, fitting, shortened } from '../src/graph/names'
import { pick } from '../src/look'
import { forgetPlaces, keepPlaces, placesOf, REMEMBERED } from '../src/graph/places'
import type { GraphAnswer, GraphLink, GraphNode } from '../src/graph/shapes'
import { toward } from '../src/graph/walk'
import type { Started } from '../src/screens/search/form'
import { underWay } from '../src/screens/storage/backups'
import { touch } from '../src/screens/storage/scopes'
import { artifactOf, REAL, taskOf } from './answers'
import { drawing, drawings } from './drawing'
import { addressesSeen, type Answers, type Asked, close, later, open, refused, settled, START } from './page'

beforeEach(() => { drawings.length = 0; forgetPlaces() })
afterEach(() => { underWay.clear(); close() })
const node = (id: string, more: Partial<GraphNode> = {}): GraphNode =>
  ({ id, type: 'document', kind: 'design', name: `the ${id}`, level: 'tenant', stage: null, status: 'active', tags: [], ...more })
const link = (source: string, target: string, type = 'explains'): GraphLink => ({ id: `${source}-${type}-${target}`, source, type, target, written_by: 'owner' })

describe('where things go', () => {
  const ids = Array.from({ length: 60 }, (_, at) => `n${at}`)
  const links = ids.slice(1).map((id, at) => [id, `n${Math.floor(at / 4)}`] as const)
  const placed = (...given: Parameters<typeof place>) => {
    const placing = place(...given)
    let turns = 0
    while (placing.go(5)) if ((turns += 1) > 5000) throw new Error('it never ends')
    return placing.places()
  }
  it('is the same each time, in whatever order they are given, and none is on another', () => {
    const first = placed(ids, links)
    expect(placed([...ids].reverse(), [...links].reverse().map(([a, b]) => [b, a] as const))).toEqual(first)
    expect(nearest(first)).toBeGreaterThanOrEqual(WIDEST)
  })
  /** How far the two that are nearest to each other are. */
  function nearest(places: Iterable<[string, Point]>): number {
    const all = [...places].map(([, at]) => at)
    let least = Infinity
    for (const [at, a] of all.entries()) for (const b of all.slice(at + 1)) least = Math.min(least, Math.hypot(a.x - b.x, a.y - b.y))
    return least
  }
  it('has no two nearer than a sign is wide, however many links pull at them', () => {
    expect([sizeOf(0), sizeOf(3), sizeOf(500)]).toEqual([18, 27, WIDEST])
    const some = ids.slice(0, 40)
    const star = some.slice(1).map((id) => [some[0] ?? '', id] as const)
    const each = some.flatMap((a, at) => some.slice(at + 1).map((b) => [a, b] as const))
    for (const joined of [[], star, each]) expect(nearest(placed(some, joined))).toBeGreaterThanOrEqual(WIDEST)
  })
  it.each([1, 2, 3])('with any filters one after the other, none lies on another and none moves (seed %i)', (seed) => {
    const chance = () => { seed = Math.imul(seed ^ (seed >>> 15), 0x2c1b3c6d) + 0x9e3779b9 | 0; return ((seed ^ (seed >>> 13)) >>> 0) / 2 ** 32 }
    const every = Array.from({ length: 400 }, (_, at) => ({ id: `a${at}`, kind: at % 6, personal: at % 7 === 0 }))
    const joined = Array.from({ length: 700 }, () => {
      const from = Math.floor(chance() * 400)
      return [`a${from}`, `a${Math.min(399, Math.floor(chance() * 30) + from)}`] as const
    })
    const seen = new Map<string, Point>()
    for (let turn = 0; turn < 14; turn += 1) {
      const [kinds, personal, from] = [Math.floor(chance() * 63) + 1, chance() < 0.3, Math.floor(chance() * 300)]
      const shown = every.filter((one) => kinds & (1 << one.kind) && (!personal || one.personal)).slice(chance() < 0.5 ? from : 0).slice(0, 120)
      const places = placed(shown.map(({ id }) => id), joined, placesOf('acme'))
      keepPlaces('acme', places)
      expect(places.size).toBe(shown.length)
      expect(nearest(places)).toBeGreaterThanOrEqual(shown.length > 1 ? WIDEST : 0)
      for (const [id, at] of places) {
        expect(at).toEqual(seen.get(id) ?? at)
        seen.set(id, at)
      }
    }
    expect(seen.size).toBeGreaterThan(300)
  })
  it('remembers where the last ones are, and no more than that', () => {
    const many = (name: string) => new Map(Array.from({ length: REMEMBERED / 2 }, (_, at) => [`${name}${at}`, { x: at * 50, y: 0 }] as const))
    keepPlaces('acme', new Map([...many('old'), ...many('b')]))
    keepPlaces('acme', new Map([['old0', { x: 0, y: 0 }], ['new', { x: 0, y: 50 }]])) // shown again: one of the last
    const kept = placesOf('acme')
    expect(kept.size).toBe(REMEMBERED)
    expect([kept.has('old0'), kept.has('old1'), kept.has('new')]).toEqual([true, false, true])
  })
  it('leaves each that has its place there, and puts a new one beside what it is linked to', () => {
    const first = placed(ids, links)
    const again = placed([...ids, 'new'], [...links, ['new', 'n59']], first)
    for (const id of ids) expect(again.get(id)).toEqual(first.get(id))
    const [at, beside] = [again.get('new'), first.get('n59')]
    expect(Math.hypot((at?.x ?? 0) - (beside?.x ?? 0), (at?.y ?? 0) - (beside?.y ?? 0))).toBeLessThan(250)
  })
  it('takes a link to itself, two of the same, one that leads out of it, and nothing at all', () => {
    const places = placed(['a', 'b'], [['a', 'a'], ['a', 'b'], ['b', 'a'], ['a', 'gone']])
    expect([...places.keys()]).toEqual(['a', 'b'])
    for (const { x, y } of places.values()) expect(Number.isFinite(x + y)).toBe(true)
    expect(placed([], []).size).toBe(0)
  })
  it('gives the page its turn: no more than it is given', () => {
    const many = place(Array.from({ length: 500 }, (_, at) => `m${at}`), [])
    expect(many.go(1)).toBe(true)
  })
})

describe('what stands out', () => {
  const links = [link('a', 'b'), link('c', 'a'), link('b', 'c'), link('d', 'd')]
  it('is one with its links and what they lead to; or what was looked for; or all of it', () => {
    expect(litOf(links, 'a', null)).toEqual({ nodes: new Set(['a', 'b', 'c']), links: new Set(['a-explains-b', 'c-explains-a']) })
    expect(litOf(links, 'd', null)).toEqual({ nodes: new Set(['d']), links: new Set(['d-explains-d']) })
    expect(litOf(links, null, new Set(['b']))).toEqual({ nodes: new Set(['b']), links: new Set() })
    expect(litOf(links, null, null)).toBeNull()
  })
  it('an arrow goes to the nearest that way, of those it may go to', () => {
    const places = new Map([['a', { x: 0, y: 0 }], ['near', { x: 10, y: 2 }], ['far', { x: 90, y: 30 }], ['up', { x: 5, y: -40 }]])
    expect(toward('a', 'ArrowRight', places, new Set(['far']))).toBe('far')
    expect(toward('a', 'ArrowRight', places, new Set())).toBeNull()
    expect(toward('a', 'ArrowUp', places, new Set(['far']))).toBeNull()
    expect([toward('a', 'ArrowRight', places, null), toward('a', 'ArrowUp', places, null)]).toEqual(['near', 'up'])
    expect(toward('a', 'ArrowLeft', places, null)).toBeNull()
    expect(toward('gone', 'ArrowLeft', places, null)).toBeNull()
  })
  it('a document is round and all else is square, and no colour is the only sign', () => {
    expect([isRound(node('a')), isRound(node('a', { type: 'scope', kind: null }))]).toEqual([true, false])
    expect(colourOf('Design')).toBe(colourOf('design'))
    expect(colourOf('my own kind')).toBe(colourOf('another'))
    expect(lineOf('explains').line).not.toBe(lineOf('supports').line)
    expect(lineOf('not_one').line).toBe('solid')
    expect(besideName(node('personal:A', { status: 'archived' }))).toEqual(['personal', 'archived'])
    expect(besideName(node('A'))).toEqual([])
    expect(nameOf(node('personal:A', { name: 'personal:personal:x' }))).toBe('personal:x')
    expect(nameOf(node('A', { name: 'personal:x' }))).toBe('personal:x') // its own name
    expect(tipOf(node('A', { name: 'x'.repeat(60) }), 'acme')).toBe(`${'x'.repeat(60)} · design · acme`)
    expect(tipOf(node('personal:A', { name: 'personal:orders', kind: null, type: 'scope', status: 'archived' }), 'acme')).toBe('orders · scope · Personal · archived')
  })
})

describe('the names on it', () => {
  it('are cut by whole letters, and each goes the way it is written', () => {
    expect(shortened('x'.repeat(28))).toBe('x'.repeat(28))
    expect([...shortened('𝒳'.repeat(200))]).toHaveLength(28)
    expect(shortened('𝒳'.repeat(200))).toMatch(/^(𝒳)+…$/u)
    expect(shortened('two\n lines')).toBe('two lines')
    expect([directionOf('תקציר 2026'), directionOf('2026 تقرير'), directionOf('2026 plan')]).toEqual(['rtl', 'rtl', 'ltr'])
  })
  it('have room, or their second place, or are left out: none is on another', () => {
    const at = (name: string, x: number, y: number) => ({ name, x, y, width: 50, height: 14 })
    const said = fitting([[at('a', 0, 0)], [at('b', 20, 5), at('b above', 20, -20)], [at('c', 30, 10), at('c above', 30, -25)], [at('d', 50, 0)]])
    expect(said.map(({ name }) => name)).toEqual(['a', 'b above', 'd'])
    expect(fitting([[at('a', 0, 0), at('a above', 0, -20)]], [at('a sign', 10, 5)]).map(({ name }) => name)).toEqual(['a above'])
  })
})

describe('the drawing', () => {
  /** What was written on a canvas of the test's own, and where: its middle, and its top. */
  let written: string[]
  let spots: Map<string, [number, number]>
  const inked: string[] = [] // the colours that it was written in
  const NODES = [
    node('A', { name: '<b>Bold</b>' }), node('personal:B', { name: 'personal:orders', status: 'archived' }),
    node('S', { type: 'scope', kind: null, name: 'sales' }),
  ]
  const LINKS = [link('A', 'S'), link('S', 'A', 'mentions'), link('A', 'A', 'supports'), link('A', 'personal:B')]
  const PLACES = new Map([['A', { x: 0, y: 0 }], ['personal:B', { x: 200, y: 0 }], ['S', { x: 0, y: 200 }]])
  async function draw(more = {}) {
    written = []
    spots = new Map()
    const pen: object = new Proxy({}, {
      get: (_, name) => name === 'measureText' ? (text: string) => ({ width: text.length * 6 })
        : name === 'fillText' ? (text: string, x: number, y: number) => { written.push(text); spots.set(text, [x, y]) }
          : name === 'canvas' ? document.createElement('canvas') : () => pen,
      set: (_, name, to: string) => { if (name === 'fillStyle' || name === 'strokeStyle') inked.push(to); return true },
    })
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(pen as never)
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(600)
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(400)
    const outer = document.createElement('div')
    const [box, names] = [document.createElement('div'), document.createElement('canvas')]
    box.style.padding = '0px' // Cytoscape.js takes it off the size, and there is no style sheet here
    outer.append(box, names)
    document.body.replaceChildren(outer)
    const none = () => undefined
    vi.useFakeTimers() // no frame is drawn: none could be
    const { openDrawing } = await vi.importActual<typeof import('../src/graph/draw')>('../src/graph/draw')
    const drawn = openDrawing({ box, names, isDark: false, wheel: true, pressed: none, opened: none, over: none, zoomed: none, tip: (id) => `all of ${id}`, ...more })
    drawn.show(NODES, LINKS, PLACES, 'A', true)
    written = []
    drawn.light(null, null, null)
    // Cytoscape.js has no canvas to draw on here: what it was handed is asked of it, and it is told
    // what a mouse would do
    const { cy } = (box as unknown as { _cyreg: { cy: Core } })._cyreg
    const one = (id: string) => cy.getElementById(id)
    const line = (id: string) => one(`link ${id}`)
    return { drawn, box, outer, cy, one, line }
  }
  it('puts no style in the page, which the console’s content rules would refuse', async () => {
    const add = vi.spyOn(document.head, 'insertBefore')
    const { drawn } = await draw()
    expect(document.querySelectorAll('style')).toHaveLength(0)
    expect(add).not.toHaveBeenCalled()
    drawn.close()
    await vi.advanceTimersByTimeAsync(1000) // Cytoscape says it was resized after it was closed
  })
  it('one that is pressed is picked, pressed twice it opens, and the ground between them lets go', async () => {
    const [pressed, opened, over] = [vi.fn(), vi.fn(), vi.fn()]
    const { drawn, cy, one, line } = await draw({ pressed, opened, over })
    one('S').emit('tap')
    one('personal:B').emit('tap')
    line('A-explains-S').emit('tap') // a line is no artifact
    cy.emit('tap')
    expect(pressed.mock.calls).toEqual([['S'], ['personal:B'], [null], [null]])
    expect(opened).not.toHaveBeenCalled()
    one('S').emit('dbltap')
    line('A-explains-S').emit('dbltap')
    expect(opened.mock.calls).toEqual([['S']])
    one('A').emit('mouseover')
    one('A').emit('mouseout')
    expect(over.mock.calls).toEqual([['A'], [null]])
    drawn.close()
  })
  it('takes the values that the page’s names of colours have as it draws: a canvas knows no name', async () => {
    const names = giveNames()
    takeLooks()
    const { drawn, one, line } = await draw()
    const its = [colourOf('scope'), colourOf('design'), lineOf('mentions').colour]
    expect(its).toEqual(['--kind-dark', '--kind-violet', '--kind-pale'])
    expect([one('S'), one('A'), line('S-mentions-A')].map((it) => it.data('colour'))).toEqual(its.map((name) => valueIn('light', name)))
    names.remove()
    drawn.close()
  })
  it('has those of the other look at once, with each thing where it was and what was picked still picked', async () => {
    const names = giveNames()
    takeLooks()
    const { drawn, cy, one, line } = await draw()
    vi.stubGlobal('OffscreenCanvas', undefined) // it has no pen here
    drawn.light(null, 'S', null)
    drawn.zoom(2)
    const [zoom, pan] = [cy.zoom(), cy.pan()]
    const rgb = (name: string, look: 'light' | 'dark') => (valueIn(look, name).slice(1).replace(/^(.)(.)(.)$/, '$1$1$2$2$3$3').match(/../g) ?? []).map((two) => parseInt(two, 16)).join(',')
    const has = () => [one('S').style('background-color'), one('S').style('border-color'), one('A').style('border-color'), one('personal:B').style('border-color'), line('S-mentions-A').style('line-color'), line('S-mentions-A').style('target-arrow-color')].map((one) => one.replace(/^rgb\(|\)$/g, ''))
    const as = (look: 'light' | 'dark') => ['--kind-dark', '--ink', '--ink', '--muted', '--kind-pale', '--kind-pale'].map((name) => rgb(name, look))
    expect(has()).toEqual(as('light'))
    inked.length = 0
    drawn.recolour(true)
    expect(has()).toEqual(as('dark'))
    expect(inked).toEqual(expect.arrayContaining(['--ink', '--muted', '--halo'].map((name) => valueIn('dark', name)))) // the names on it, too
    expect(inked).toContain(`rgba(${rgb('--kind-dark', 'dark')},1)`) // and no frame had to come: paper waits for none
    expect([cy.zoom(), cy.pan(), one('S').hasClass('picked')]).toEqual([zoom, pan, true])
    drawn.show([...NODES, node('T', { type: 'task', kind: null })], LINKS, PLACES, 'A', false)
    expect(one('T').data('colour')).toBe(valueIn('dark', '--kind-purple')) // what comes later has it
    drawn.recolour(false)
    expect(has()).toEqual(as('light'))
    vi.unstubAllGlobals()
    names.remove()
    drawn.close()
  })
  it('has its colours too where the system puts its own in place of a page’s (Windows’ contrast themes)', async () => {
    const names = giveNames()
    takeLooks({ isForced: true })
    for (const look of ['light', 'dark'] as const) expect(['--ink', '--halo', '--kind-red'].map((name) => valueOf(name, look === 'dark'))).toEqual(['--ink', '--halo', '--kind-red'].map((name) => valueIn(look, name)))
    names.remove()
  })
  it('says which name nobody gave, and draws in no other colour instead', () => {
    const names = giveNames()
    expect(() => valueOf('--kind-rde', false)).toThrow('--kind-rde')
    names.remove()
  })
  it('draws each with its shape, and an edge that says whose it is and what became of it', async () => {
    const { drawn, one, line } = await draw()
    const looks = (id: string) => ['shape', 'border-style', 'border-width'].map((name) => one(id).style(name))
    drawn.show([...NODES, node('OLD', { status: 'superseded' }), node('D')], LINKS, PLACES, 'A', true)
    expect(looks('D')).toEqual(['ellipse', 'solid', '2px']) // a document
    expect(looks('S')).toEqual(['round-rectangle', 'solid', '2px']) // anything else
    expect(looks('OLD')).toEqual(['ellipse', 'dashed', '2px'])
    expect(looks('A')).toEqual(['ellipse', 'solid', '3px']) // the one in the middle
    expect(one('OLD').style('background-opacity')).toBe('0.25')
    drawn.show([node('personal:C'), node('D')], [], PLACES, null, true)
    expect(looks('personal:C')).toEqual(['ellipse', 'double', '4px'])
    drawn.show(NODES, LINKS, PLACES, 'A', true)
    expect([one('S').width(), one('A').width()]).toEqual([sizeOf(2), sizeOf(5)]) // a link to itself has two ends
    expect(one('S').position()).toEqual(PLACES.get('S'))
    expect(['A-explains-S', 'S-mentions-A', 'A-supports-A'].map((id) => line(id).style('line-style'))).toEqual(['solid', 'dashed', 'dotted'])
    expect([line('S-mentions-A').source().id(), line('S-mentions-A').target().id()]).toEqual(['S', 'A'])
    expect(line('S-mentions-A').style('target-arrow-shape')).toBe('triangle')
    drawn.close()
  })
  it('makes all pale but what stands out, and marks the one that is picked', async () => {
    const { drawn, one, line } = await draw()
    const pale = () => ['A', 'personal:B', 'S'].filter((id) => Number(one(id).style('opacity')) < 0.5)
    drawn.light(litOf(LINKS, 'S', null), 'S', null)
    expect(pale()).toEqual(['personal:B'])
    expect(Number(line('A-explains-personal:B').style('opacity'))).toBeLessThan(0.5)
    expect(line('A-explains-S').style('opacity')).toBe('1')
    expect([line('A-explains-S').style('width'), line('A-explains-personal:B').style('width')]).toEqual(['2.5px', '1.5px'])
    expect(['S', 'A'].map((id) => one(id).style('outline-width'))).toEqual(['3px', '0px'])
    drawn.light(litOf(LINKS, null, new Set(['A'])), null, null) // what was looked for by name
    expect(pale()).toEqual(['personal:B', 'S'])
    expect(one('S').style('outline-width')).toBe('0px')
    drawn.show(NODES, LINKS, PLACES, 'A', false) // drawn again, the same stands out
    expect(pale()).toEqual(['personal:B', 'S'])
    drawn.light(null, null, null)
    expect(pale()).toEqual([])
    drawn.close()
  })
  it('has all of it in sight until its reader moves it, and then stays where that was', async () => {
    const zoomed = vi.fn()
    const { drawn, cy } = await draw({ zoomed })
    const where = () => ({ ...cy.pan(), zoom: cy.zoom() })
    const inSight = () => { const { x1, x2, y1, y2 } = cy.nodes().renderedBoundingBox(); return x1 >= 0 && y1 >= 0 && x2 <= 600 && y2 <= 400 }
    const all = where()
    expect(inSight()).toBe(true)
    drawn.zoom(2)
    expect(zoomed).toHaveBeenLastCalledWith(all.zoom * 2)
    expect(inSight()).toBe(false)
    const moved = where()
    drawn.show(NODES, LINKS, PLACES, 'A', false) // a later answer to the same question
    expect(where()).toEqual(moved)
    drawn.show(NODES, LINKS, PLACES, 'A', true) // another question
    expect(where()).toEqual(all)
    cy.panBy({ x: 5000, y: 0 })
    cy.emit('dragpan') // by the mouse
    drawn.show(NODES, LINKS, PLACES, 'A', false)
    expect(cy.pan().x).toBe(all.x + 5000)
    drawn.fit()
    expect(where()).toEqual(all)
    drawn.show([node('A')], [], PLACES, null, true) // one alone is not blown up
    expect(cy.zoom()).toBeLessThanOrEqual(1.25)
    drawn.close()
  })
  it('moves as far as it takes to see one, and no further', async () => {
    const { drawn, cy, one } = await draw()
    const before = { ...cy.pan() }
    drawn.reveal('S') // it is in sight
    drawn.reveal('gone')
    expect(cy.pan()).toEqual(before)
    cy.panBy({ x: 0, y: 5000 })
    drawn.reveal('S')
    const { x, y } = one('S').renderedPosition()
    expect([cy.pan().x, Math.round(y)]).toEqual([before.x, 400 - 44])
    expect(x).toBeGreaterThan(0)
    drawn.close()
  })
  it('writes names as text, with whose they are and what became of them', async () => {
    const { drawn, box } = await draw()
    expect(written).toEqual(['<b>Bold</b>', 'design, this one', 'sales', 'orders', 'design, personal, archived', 'scope'])
    written = []
    drawn.light(litOf(LINKS, 'S', null), 'S', 'S') // with what its links mean, and no other name
    expect(written).toEqual(expect.arrayContaining(['sales', '<b>Bold</b>', 'explains']))
    expect(written).not.toContain('orders')
    expect(box.title).toBe('all of S') // under the mouse
    drawn.light(null, null, null)
    expect(box.title).toBe('')
    drawn.close()
  })
  it('says what kind each is in words, once every name that fits has its room', async () => {
    const { drawn } = await draw()
    // two beside each other: the kind of the first would lie on the name of the second
    const places = new Map([['A', { x: 0, y: 0 }], ['S', { x: 10, y: 46 }]])
    drawn.show([node('A', { name: 'above' }), node('S', { type: 'scope', kind: null, name: 'below' })], [link('A', 'S')], places, null, true)
    written = []
    drawn.light(null, null, null)
    expect(written.slice(0, 2)).toEqual(['above', 'below'])
    drawn.close()
  })
  it('has the picked one on top, its sign and its name, also while the mouse is over another', async () => {
    const { drawn, cy, one } = await draw()
    // the name of the one above it would lie on it
    const places = new Map([['A', { x: 0, y: 0 }], ['S', { x: 0, y: 22 }]])
    drawn.show([node('A', { name: 'first' }), node('S', { name: 'second' })], [], places, null, true)
    const nearly = (name: string) => Math.abs((spots.get(name)?.[1] ?? 0) + 7 - one('S').renderedPosition().y)
    drawn.light(null, null, null)
    expect(nearly('first')).toBeLessThan(20)
    written = []
    drawn.light(litOf([], 'S', null), 'S', null)
    drawn.light(null, 'S', null)
    expect(nearly('first')).toBeGreaterThan(20)
    written = []
    drawn.light(litOf([], 'A', null), 'S', 'A')
    expect(written).toEqual(expect.arrayContaining(['second', 'first']))
    expect([one('S').style('opacity'), Number(one('S').style('z-index'))]).toEqual(['1', 1])
    for (let n = 1; n <= 40; n += 1) { // its own sign never takes the room under it
      cy.zoom(0.31 + n * 0.017)
      cy.panBy({ x: 0.37, y: 0.83 })
      drawn.light(litOf([], 'S', null), 'S', null)
      expect((spots.get('second') ?? [0, 0])[1]).toBeGreaterThan(one('S').renderedPosition().y)
    }
    drawn.close()
  })
  it('gives the picked one its name before any other, also the one under the mouse', async () => {
    const { drawn } = await draw()
    const three = ['one', 'two', 'three'].map((name) => node(name, { name }))
    // so near each other that no name fits beside that of the picked one and its sign
    drawn.show(three, [], new Map(three.map(({ id }, at) => [id, { x: at * 6, y: 0 }])), null, true)
    for (const [picked, over] of [['three', 'two'], ['two', 'three'], ['one', 'three']] as const) {
      written = []
      drawn.light(null, picked, over)
      expect(written).toEqual([picked, 'design'])
    }
    drawn.close()
  })
  it('leaves Ctrl and the wheel to the browser, which zooms the page', async () => {
    const { drawn, box } = await draw()
    const turn = (ctrlKey: boolean) => {
      const wheel = Object.assign(new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: 100 }), { ctrlKey })
      const inner = vi.fn()
      box.addEventListener('wheel', inner)
      box.dispatchEvent(wheel)
      box.removeEventListener('wheel', inner)
      return [inner.mock.calls.length, wheel.defaultPrevented]
    }
    expect(turn(true)).toEqual([0, false])
    expect(turn(false)[0]).toBe(1)
    drawn.close()
  })
})

const LEVEL = '/api/levels/acme'
const GRAPH = REAL.graph.level
const [SALES, OLD, SNIPPETS] = GRAPH.nodes.map(({ id }) => id) as [string, string, string]
type Page = Awaited<ReturnType<typeof open>>
const show = (query = '', more: Answers = {}, name = '', level = 'acme') =>
  open(`/l/${level}/graph${query}`, { [`/api/levels/${level}/graph`]: GRAPH, ...more }, name ? { name } : {})
/** What it asked last, but for which answer it has. */
const asked = (page: Page) => {
  const question = { ...page.of('/graph').at(-1)?.query }
  delete question.unless_state
  return question
}
const headed = (page: Page) => page.the('main .title-line + .muted', '').textContent
const card = (page: Page) => page.the('section[aria-label=Picked]', '')
const at = (page: Page) => document.getElementById(page.the('.graph', '').getAttribute('aria-activedescendant') ?? '')?.textContent ?? null
const query = () => Object.fromEntries(new URLSearchParams(location.search))
const checks = (page: Page, group: string) => [...page.the(`[role=group][aria-label="${group}"]`, '').querySelectorAll('label')].map((label) => label.textContent)
const EMPTY: GraphAnswer = { nodes: [], links: [], counts: [{ filter: 'total', value: null, count: 0 }], more_links: false, state: 'none', unchanged: false }

describe('screen 13', () => {
  it('draws every artifact of the level and personal’s, with the links between them', async () => {
    const page = await show()
    expect(asked(page)).toEqual({ limit: '500' })
    expect(headed(page)).toBe('acme and Personal · 4 artifacts · 3 links')
    const [first, ...others] = drawing().shown
    expect(others).toEqual([])
    expect(first).toMatchObject({ nodes: GRAPH.nodes.map(({ id }) => id), links: GRAPH.links.map(({ id }) => id), middle: null, anew: true })
    expect(first?.places.size).toBe(4)
    // and the same as a list, for who does not see it
    const options = page.all('.graph [role=option]').map((e) => e.textContent)
    expect(options).toEqual(['old, scope, superseded, 2 links', 'raw, scope, 1 link', 'sales, scope, 3 links', 'snippets, scope, personal, 0 links'])
  })
  it('says to a screen reader what it has now: how many, what was cut, that it asks, that nothing matches', async () => {
    const said = (page: Page) => page.all('main [role=status]').map((e) => e.textContent?.replace(/\s+/g, ' ').trim()).filter(Boolean)
    let answer: (value: unknown) => void = () => undefined
    const page = await show('', { [`${LEVEL}/graph`]: () => new Promise((resolve) => { answer = resolve }) })
    expect(said(page)).toContain('Asking for the graph of acme…')
    const there = page.all('main [role=status]')
    answer({ ...GRAPH, counts: [{ filter: 'total', value: null, count: 5005 }] })
    await settled()
    expect(said(page)[0]).toContain('4 of 5,005 artifacts')
    expect(said(page).join()).toContain('Pick a filter to see the others')
    page.answers[`${LEVEL}/graph`] = { ...EMPTY, counts: GRAPH.counts }
    await page.press('Alt+W')
    expect(said(page).join()).toContain('Nothing matches these filters')
    for (const region of there) expect(region.isConnected).toBe(true) // one that is made with its words is not heard
  })
  it('says whose artifacts these are', async () => {
    expect(headed(await show())).toMatch(/^acme and Personal · /)
    close()
    expect(headed(await show('?level=tenant'))).toMatch(/^acme · /)
    close()
    expect(headed(await show('?level=personal'))).toMatch(/^Personal · /)
  })
  it('narrows by level, kind, tag and type of link, each in the address and each a step back', async () => {
    const page = await show()
    expect(checks(page, 'Kind')).toEqual(['scope4'])
    expect(checks(page, 'Link type')).toEqual(['derived_from1', 'references1', 'supersedes1'])
    await page.click(page.the('[aria-label=Level] input[type=radio][value=personal]', ''))
    await page.click(page.the('[aria-label=Kind] input', ''))
    await page.click(page.button('#eu'))
    for (const label of page.all('[aria-label="Link type"] label').slice(0, 2)) await page.click(label)
    await page.press('Alt+W')
    expect(asked(page)).toEqual({ level: 'personal', kinds: 'scope', tags: 'eu', link_types: 'derived_from,references', linked: 'true', limit: '500' })
    expect(query()).toEqual({ level: 'personal', kinds: 'scope', tags: 'eu', links: 'derived_from,references', linked: 'true' })
    await page.click(page.the('[aria-label="Link type"] label', 'derived_from'))
    expect(asked(page)?.link_types).toBe('references')
    await page.press('Alt+X')
    expect(query()).toEqual({})
    expect(asked(page)).toEqual({ limit: '500' })
    window.history.back()
    await later(100)
    expect(query().links).toBe('references')
  })
  it('keeps a filter that is ticked and has nothing left, to be taken away again', async () => {
    const page = await show('?kinds=runbook&links=explains', { [`${LEVEL}/graph`]: { ...EMPTY, counts: GRAPH.counts } })
    expect(checks(page, 'Kind')).toEqual(['runbook0', 'scope4'])
    expect(checks(page, 'Link type')[1]).toBe('explains0')
    expect(page.the('.empty', '').textContent).toContain('Nothing matches these filters')
    expect(page.all('.graph')).toEqual([])
  })
  it('one that is pressed is picked: it and its links stand out, and the card says them', async () => {
    const page = await show()
    expect(card(page).textContent).toContain('Nothing picked')
    drawing().opening.pressed(SALES)
    await settled()
    expect(drawing().picked).toBe(SALES)
    expect(drawing().lit?.nodes.size).toBe(3)
    const said = card(page).textContent
    expect(said).toMatch(/scope · acme.*sales.*building.*#orders.*3 links in this graph/)
    expect(said).toMatch(/supersedes →\s*old.*← references\s*old.*derived_from →\s*raw/)
    expect(query()).toEqual({}) // the arrows may pass many in a second
    await later(300)
    expect(query()).toEqual({ picked: SALES })
    await page.click([...card(page).querySelectorAll('button')].find((e) => e.textContent?.includes('raw')) as HTMLElement)
    expect(at(page)).toContain('raw')
    expect(document.activeElement?.className).toBe('graph') // the button went with the card
    drawing().opening.pressed(null) // the ground
    await settled()
    expect([drawing().picked, drawing().lit]).toEqual([null, null])
  })
  it('one that is picked while the address still gets the last one stays picked', async () => {
    await show()
    const raw = GRAPH.nodes.find(({ name }) => name === 'raw')?.id ?? ''
    drawing().opening.pressed(SALES)
    await settled()
    vi.advanceTimersByTime(200) // the address is being told, which takes a moment
    drawing().opening.pressed(raw)
    await settled()
    expect(drawing().picked).toBe(raw)
    await later(300)
    expect(query()).toEqual({ picked: raw })
  })
  it('opens the page of one that is pressed twice, and Back finds it picked', async () => {
    const page = await show()
    drawing().opening.pressed(SALES)
    drawing().opening.opened(SALES)
    await later(300)
    expect(location.pathname).toBe('/l/acme/storage/scopes/sales') // a scope
    expect(drawings[0]?.closed).toBe(true)
    window.history.back()
    await later(100)
    expect([location.pathname, query()]).toEqual(['/l/acme/graph', { picked: SALES }])
    expect(at(page)).toContain('sales')
  })
  it('is walked by keys alone: the arrows along the links, Enter opens, Esc lets go', async () => {
    const page = await show()
    await page.press('Alt+G')
    expect(document.activeElement?.getAttribute('role')).toBe('listbox')
    expect(at(page)).toBeNull()
    await page.press('ArrowRight')
    expect(at(page)).toContain('sales') // the one with the most links
    const seen = new Set<string | null>()
    for (const key of ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown']) {
      drawing().opening.pressed(SALES)
      await settled()
      await page.press(key)
      seen.add(at(page))
    }
    expect([...seen].join()).toMatch(/old|raw/)
    expect([...seen].join()).not.toContain('snippets') // nothing links the two
    await page.press('Home')
    expect(at(page)).toContain('old')
    await page.press('PageDown')
    expect(at(page)).toContain('raw')
    await page.press('End')
    await page.press('PageDown')
    expect(at(page)).toContain('snippets')
    expect(drawing().calls).toContain(`reveal ${SNIPPETS}`)
    await page.press('Escape')
    expect(at(page)).toBeNull()
    for (const key of ['=', '-', '0']) await page.press(key)
    expect(drawing().calls.slice(-3)).toEqual(['zoom 1.25', 'zoom 0.8', 'fit'])
    await page.press('Home')
    await page.press('Enter')
    await later(300)
    expect(location.pathname).toBe('/l/acme/storage/scopes/old')
  })
  it('an arrow follows a link or stays and says so, and Shift with it goes to the nearest', async () => {
    const [a, b, c] = [node('A'), node('B'), node('C')]
    const page = await show('?picked=A', { [`${LEVEL}/graph`]: { ...GRAPH, nodes: [a, b, c], links: [link('A', 'B')] } })
    const { places } = drawing().shown[0] ?? { places: new Map<string, Point>() }
    /** The arrow that goes from A to this one. */
    const to = (id: string) => {
      const [from, there] = [places.get('A') ?? { x: 0, y: 0 }, places.get(id) ?? { x: 0, y: 0 }]
      const [x, y] = [there.x - from.x, there.y - from.y]
      return Math.abs(x) > Math.abs(y) ? (x > 0 ? 'ArrowRight' : 'ArrowLeft') : y > 0 ? 'ArrowDown' : 'ArrowUp'
    }
    const says = () => page.the('.graph-says[role=status]', '').textContent
    expect(says()).toBe('')
    await page.press('Alt+G')
    const none = ['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp'].filter((key) => key !== to('B'))
    for (const key of none) {
      await page.press(key)
      expect(at(page)).toContain('the A')
      expect(says()).toMatch(/^the A is linked to nothing (on its (right|left)|above it|below it)\. Shift and the same arrow goes to the nearest one\.$/)
    }
    await page.press(to('B'))
    expect([at(page)?.includes('the B'), says()]).toEqual([true, ''])
    drawing().opening.pressed('A')
    await settled()
    await page.press(`Shift+${to('C')}`)
    expect(at(page)).not.toContain('the A')
    drawing().opening.pressed('A')
    await settled()
    const empty = none.find((key) => key !== to('C')) ?? ''
    await page.press(`Shift+${empty}`)
    expect(at(page)).toContain('the A')
    expect(says()).toMatch(/^Nothing is /)
    expect(page.text).toContain('Shift and an arrow goes to the nearest one, linked or not')
  })
  it('leaves Alt and Ctrl with a key to the browser and the page', async () => {
    const page = await show(`?picked=${SALES}`)
    await page.press('Alt+G')
    const box = page.the('.graph', '')
    for (const more of [{ altKey: true }, { ctrlKey: true }, { metaKey: true }]) {
      for (const key of ['ArrowLeft', 'ArrowRight', '0', '-', 'End']) { // Back; how large the browser shows the page
        const event = new KeyboardEvent('keydown', { key, cancelable: true, ...more }) // to the graph alone: Alt and an arrow is the page's Back
        box.dispatchEvent(event)
        expect(event.defaultPrevented).toBe(false)
      }
    }
    expect(at(page)).toContain('sales')
    expect(drawing().calls).toEqual([])
  })
  it('the mouse over one lights it up with its links, and what is picked again when it goes on', async () => {
    const page = await show(`?picked=${SALES}`)
    expect(drawing().lit?.nodes.size).toBe(3)
    drawing().opening.over(SNIPPETS)
    await settled()
    expect([drawing().over, drawing().picked, drawing().lit?.nodes]).toEqual([SNIPPETS, SALES, new Set([SNIPPETS])])
    expect(at(page)).toContain('sales')
    drawing().opening.over(null)
    await settled()
    expect([drawing().over, drawing().lit?.nodes.size]).toEqual([null, 3])
  })
  it('of two answers only the later one is drawn, also when the first is still being laid out', async () => {
    const page = await show()
    let now = performance.now()
    const clock = vi.spyOn(performance, 'now').mockImplementation(() => (now += 5)) // each step takes a while
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, nodes: [...GRAPH.nodes, node('FIRST')] }
    vi.advanceTimersByTime(15_100)
    await settled()
    expect(drawing().shown).toHaveLength(1) // it is not laid out yet
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, nodes: [...GRAPH.nodes, node('SECOND')] }
    await page.press('Alt+W')
    await later(2000)
    clock.mockRestore()
    const drawn = drawing().shown.slice(1).map(({ nodes }) => nodes.filter((id) => ['FIRST', 'SECOND'].includes(id)))
    expect(drawn).toEqual([['SECOND']])
  })
  it('asks whether anything changed, and has its picture and its card stay while nothing did', async () => {
    const page = await show(`?picked=${SALES}`, { [`${LEVEL}/graph`]: { ...GRAPH, state: 'one' } })
    const states = () => page.of('/graph').map(({ query }) => query.unless_state)
    page.answers[`${LEVEL}/graph`] = { ...EMPTY, counts: undefined, state: 'one', unchanged: true }
    await later(15_100)
    expect([headed(page), at(page), drawing().shown.length]).toEqual(['acme and Personal · 4 artifacts · 3 links', 'sales, scope, 3 links', 1])
    // something that is not in the picture changed: it is not drawn again, and the next is asked by the new state
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, state: 'two' }
    await later(15_100)
    expect(drawing().shown).toHaveLength(1)
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, state: 'three', nodes: [...GRAPH.nodes, node('NEW')] }
    await later(15_100)
    expect(drawing().shown.at(-1)?.nodes).toContain('NEW')
    await later(15_100)
    expect(states()).toEqual([undefined, 'one', 'one', 'two', 'three'])
  })
  it('has the colours of the look as that changes, and the light ones on paper', async () => {
    await show()
    expect([drawing().opening.isDark, drawing().calls]).toEqual([false, []])
    pick('dark')
    expect(drawing().calls).toEqual(['dark'])
    window.dispatchEvent(new Event('beforeprint'))
    expect(drawing().calls).toEqual(['dark', 'light']) // by the time the page is told, as the browser waits for nothing
    window.dispatchEvent(new Event('afterprint'))
    expect(drawing().calls).toEqual(['dark', 'light', 'dark'])
    expect(drawing().shown).toHaveLength(1)
    pick('')
  })
  it('opens in the look that the page has, and hears nothing of paper once it is left', async () => {
    const heard = new Map<string, Set<unknown>>()
    const [add, remove] = [window.addEventListener.bind(window), window.removeEventListener.bind(window)]
    vi.spyOn(window, 'addEventListener').mockImplementation((...given: Parameters<typeof add>) => { heard.set(given[0], (heard.get(given[0]) ?? new Set()).add(given[1])); add(...given) })
    vi.spyOn(window, 'removeEventListener').mockImplementation((...given: Parameters<typeof remove>) => { heard.get(given[0])?.delete(given[1]); remove(...given) })
    const written = document.head.appendChild(Object.assign(document.createElement('meta'), { name: 'color-scheme', content: 'dark' })) // as the server does
    const page = await show()
    expect([drawing().opening.isDark, drawing().calls]).toEqual([true, []])
    const paper = () => ['beforeprint', 'afterprint'].map((name) => heard.get(name)?.size)
    expect(paper()).toEqual([1, 1])
    await page.click(page.the('nav a', 'Tasks'))
    expect([page.all('.graph').length, paper()]).toEqual([0, [0, 0]])
    written.remove()
  })
  it('zooms and fits by its buttons, and says how large it is', async () => {
    const page = await show()
    await page.press('Alt+P')
    await page.press('Alt+O')
    await page.press('Alt+B')
    expect(drawing().calls).toEqual(['zoom 1.25', 'zoom 0.8', 'fit'])
    drawing().opening.zoomed(0.791)
    await settled()
    expect(page.the('.graph-scale', '').textContent).toBe('79%')
    expect(drawing().opening.wheel).toBe(true)
  })
  it('shows only the neighbours of one, to a depth, and everything again', async () => {
    const page = await show('', { [`${LEVEL}/graph`]: ({ query: q }: Asked) => (q.id ? REAL.graph.near : GRAPH) })
    drawing().opening.pressed(SALES)
    await settled()
    await page.press('Alt+N')
    expect(asked(page)).toEqual({ id: SALES, depth: '1', limit: '500' })
    expect(page.text).toContain('Only what is linked to sales')
    expect(drawing().shown.at(-1)).toMatchObject({ middle: SALES, anew: true })
    expect(document.activeElement?.className).toBe('graph')
    await page.click(page.the('[aria-label="Steps away"] input[value="3"]', ''))
    expect(asked(page)).toEqual({ id: SALES, depth: '3', limit: '500' })
    expect(query()).toEqual({ near: SALES, depth: '3', picked: SALES })
    await page.press('Alt+E')
    expect(asked(page)).toEqual({ limit: '500' })
    expect(query()).toEqual({ picked: SALES })
  })
  it('offers every type of link near one, also those that alone lead to nothing', async () => {
    const counts = [['link_type', 'explains', 2], ['link_type', 'solves', 0], ['total', null, 4], ['links', null, 3]].map(([filter, value, count]) => ({ filter, value, count }))
    const page = await show(`?near=${SALES}`, { [`${LEVEL}/graph`]: { ...REAL.graph.near, counts } })
    expect(checks(page, 'Link type')).toEqual(['explains2', 'solves0'])
  })
  it('Back has the one picked that was, and another one’s neighbours begin one step away', async () => {
    const page = await show(`?picked=${SALES}`, { [`${LEVEL}/graph`]: ({ query: q }: Asked) => (q.id ? { ...REAL.graph.near, nodes: GRAPH.nodes } : GRAPH) })
    await page.press('Alt+N')
    await page.click(page.the('[aria-label="Steps away"] input[value="3"]', ''))
    drawing().opening.pressed(OLD)
    await later(300)
    expect(query()).toEqual({ near: SALES, depth: '3', picked: OLD })
    await page.press('Alt+N')
    expect(asked(page)).toEqual({ id: OLD, depth: '1', limit: '500' })
    for (let back = 0; back < 3; back += 1) {
      window.history.back()
      await later(100)
    }
    expect(query()).toEqual({ picked: SALES })
    expect(at(page)).toContain('sales')
  })
  it('gives the graph the focus on its own side of two pages', async () => {
    const page = await show(`?picked=${SALES}`)
    await page.press('Alt+J')
    await settled()
    expect(drawings).toHaveLength(2)
    await page.press('Alt+N')
    expect(document.activeElement?.className).toBe('graph')
    expect(document.activeElement?.closest('.beside-page')).not.toBeNull()
  })
  it('says that the one it is about is gone, with the way back', async () => {
    const page = await show(`?near=${OLD}`, { [`${LEVEL}/graph`]: ({ query: q }: Asked) => (q.id ? refused(404, 'ARTIFACT_NOT_FOUND', 'no', 'Look.') : GRAPH) })
    expect(page.the('.empty', '').textContent).toContain('not here any more')
    await page.press('Alt+E')
    expect(headed(page)).toContain('4 artifacts')
    expect(document.activeElement?.className).toBe('graph')
  })
  it('lights up what is typed, asks nothing for it, and has it in no address', async () => {
    const page = await show()
    const seen = addressesSeen()
    await page.type('Light up by name', 'S') // in any case
    expect(drawing().lit?.nodes).toEqual(new Set([SALES, SNIPPETS]))
    page.the('main [role=status]', '“S” is in 2 names here')
    expect(page.of('/graph')).toHaveLength(1)
    await page.press('Enter', page.the('input[type=search]', 'Light up'))
    expect([at(page), document.activeElement?.className]).toEqual(['sales, scope, 3 links', 'graph'])
    await page.press('PageDown') // the next of them, not of all
    expect(at(page)).toContain('snippets')
    await page.type('Light up by name', 'zebra')
    page.the('main [role=status]', '“zebra” is in no name here')
    expect(drawing().lit?.nodes.size).toBe(0)
    expect(seen()).not.toContain('zebra')
  })
  it('Enter right after typing goes by what was typed', async () => {
    const page = await show()
    await page.fill('Light up by name', 'old')
    await page.press('Enter')
    expect(at(page)).toContain('old')
  })
  it('says what a cut left out: artifacts, links, and those to runs', async () => {
    const counts = [['total', 5005], ['links', 20_000], ['runs', 4491]].map(([filter, count]) => ({ filter, value: null, count }))
    const page = await show('', { [`${LEVEL}/graph`]: { ...GRAPH, counts, more_links: true, links: [...GRAPH.links, link(SALES, 'run:01K0000000000000000000RUN1', 'produced_by')] } })
    expect(headed(page)).toBe('acme and Personal · 4 of 5,005 artifacts · 3 of 20,000 links')
    const notes = page.all('.is-cut').map((e) => e.textContent)
    expect(notes[0]).toContain('4 artifacts that changed last, of 5,005. Pick a filter')
    expect(notes[1]).toContain('Only the newest 3 links between them show. Pick a type of link')
    expect(notes[2]).toContain('4,491 links to runs are not drawn') // also those that are not in the answer
    expect(drawing().shown[0]?.links).toHaveLength(3) // no picture has a run
    drawing().opening.pressed(SALES)
    await settled()
    expect(card(page).querySelector('a[href="/l/acme/runs/01K0000000000000000000RUN1"]')).not.toBeNull()
    expect(card(page).textContent).toContain('does not have every link')
  })
  it('says of a cut of those with a link that each has one it is linked to', async () => {
    const counts = [{ filter: 'total', value: null, count: 602 }]
    const page = await show('?linked=true', { [`${LEVEL}/graph`]: { ...GRAPH, counts } })
    expect(page.the('.is-cut', '').textContent).toContain('4 artifacts that changed last, each with one it is linked to, of 602.')
  })
  it('names a run of Personal and leads to none: this level’s history does not have it', async () => {
    const page = await show(`?picked=${SNIPPETS}`, { [`${LEVEL}/graph`]: { ...GRAPH, links: [link(SNIPPETS, 'personal:run:01K0000000000000000000RUN1', 'produced_by')] } })
    expect(card(page).textContent).toContain('a run in Personal')
    expect(card(page).querySelectorAll('a[href*="/runs/"]')).toHaveLength(0)
  })
  it('is drawn again only when it changed, and then has all where it was', async () => {
    const page = await show()
    await later(16_000)
    expect(page.of('/graph').length).toBeGreaterThan(1)
    expect(drawing().shown).toHaveLength(1)
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, nodes: [...GRAPH.nodes, node('NEW')] }
    await later(16_000)
    const [first, second] = drawing().shown
    expect(second).toMatchObject({ anew: false, nodes: expect.arrayContaining(['NEW']) })
    for (const [id, place] of first?.places ?? []) expect(second?.places.get(id)).toEqual(place)
  })
  it('says so when a later answer could not be drawn', async () => {
    const page = await show()
    vi.spyOn(drawing().shown, 'push').mockImplementation(() => { throw new Error('no room') })
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, nodes: [...GRAPH.nodes, node('NEW')] }
    await later(16_000)
    expect(page.the('.graph-box .error', '').textContent).toContain('PAGE_FAILED')
  })
  describe('while a backup is restored, which has the level to itself', () => {
    const BUSY = refused(503, 'LEVEL_BUSY', 'backup.restore has this level to itself', 'Try again when it has ended.')
    const BEFORE = { ...GRAPH, nodes: [...GRAPH.nodes, node('OF-LATER')] }
    const begins = () => underWay.set('acme', { what: 'backup.restore', now: { ended: false, progress: { done: 1024, total: 4096 } } as Started })
    const ends = () => { underWay.delete('acme'); touch() } // as the page of the backups says it
    it('says so as every page does, with no error, and then is asked at once and draws the level as restored', async () => {
      const page = await show('', { [`${LEVEL}/graph`]: BEFORE })
      expect(drawing().shown.at(-1)?.nodes).toContain('OF-LATER')
      begins()
      page.answers[`${LEVEL}/graph`] = BUSY
      await later(16_000)
      expect(page.of('/graph').length).toBeGreaterThan(1)
      expect(page.the('.note', '').textContent).toMatch(/Restoring acme: 1.0 KiB of 4.0 KiB.*The pages of acme wait/)
      expect(page.all('[role=alert]')).toEqual([])
      page.answers[`${LEVEL}/graph`] = GRAPH
      ends()
      await settled() // not in 5 seconds, or 15
      expect(drawing().shown.at(-1)?.nodes).toEqual(GRAPH.nodes.map(({ id }) => id))
      expect(page.text).not.toContain('OF-LATER')
      expect(page.all('.note')).toEqual([])
    })
    it('opened meanwhile, waits and says no error', async () => {
      begins()
      const page = await show('', { [`${LEVEL}/graph`]: BUSY })
      expect(page.text).toContain('Asking for the graph of acme')
      expect(page.all('[role=alert]')).toEqual([])
      page.answers[`${LEVEL}/graph`] = GRAPH
      ends()
      await settled()
      expect(drawing().shown).toHaveLength(1)
    })
    it('leaves nothing of before beside an artifact that is not in the level as restored', async () => {
      const page = await show(`?near=${SALES}&picked=${SALES}`)
      expect(card(page).textContent).toContain('sales')
      page.answers[`${LEVEL}/graph`] = refused(404, 'ARTIFACT_NOT_FOUND', 'no artifact has this id', 'Look.')
      ends()
      await settled()
      const main = page.the('main', '').textContent
      expect(main).toContain('This artifact is not here any more')
      expect(main).not.toMatch(/sales|\d+ artifacts/)
      page.answers[`${LEVEL}/graph`] = GRAPH
      await page.press('Alt+E')
      expect(drawing().shown.at(-1)?.nodes).toEqual(GRAPH.nodes.map(({ id }) => id))
    })
    it('one that was begun elsewhere is said with what the server says, and is asked for again', async () => {
      const page = await show('', { [`${LEVEL}/graph`]: BEFORE })
      page.answers[`${LEVEL}/graph`] = refused(503, 'LEVEL_BEING_RESTORED', 'this level is being restored from a backup', 'Try again when it is over.')
      await later(15_000)
      expect(page.the('[role=alert]', '').textContent).toMatch(/LEVEL_BEING_RESTORED.*being restored from a backup/)
      page.answers[`${LEVEL}/graph`] = GRAPH
      await later(5_100)
      expect(page.all('[role=alert]')).toEqual([])
      expect(drawing().shown.at(-1)?.nodes).not.toContain('OF-LATER')
    })
  })
  it('what was picked and is gone meanwhile is said, and nothing breaks', async () => {
    const page = await show(`?picked=${SALES}`)
    expect(at(page)).toContain('sales')
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, nodes: GRAPH.nodes.filter(({ id }) => id !== SALES) }
    await later(16_000)
    expect(card(page).textContent).toContain('What was picked is not in this graph now')
    expect(drawing().picked).toBeNull()
    expect(drawing().shown.at(-1)?.links).toEqual([]) // each led to it
  })
  it('keeps the focus on the page when what has it goes with an artifact that is deleted elsewhere', async () => {
    const page = await show(`?picked=${SALES}`)
    const inCard = (what: string) => [...card(page).querySelectorAll<HTMLElement>('a, button')].find((e) => e.textContent?.includes(what))
    inCard('Open its page')?.focus()
    expect(card(page).contains(document.activeElement)).toBe(true)
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, nodes: GRAPH.nodes.filter(({ id }) => id !== SALES) }
    await later(16_000)
    expect(document.activeElement?.className).toBe('graph')
    // one link of it alone
    page.answers[`${LEVEL}/graph`] = GRAPH
    await later(16_000)
    drawing().opening.pressed(SALES)
    await settled()
    inCard('raw')?.focus()
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, nodes: GRAPH.nodes.filter(({ name }) => name !== 'raw') }
    await later(16_000)
    expect(document.activeElement?.className).toBe('graph')
    // and the graph itself, when nothing is left: what the page says to do then
    page.answers[`${LEVEL}/graph`] = EMPTY
    await later(16_000)
    expect(document.activeElement?.textContent).toContain('Write a document')
  })
  it('leaves the focus where it is when it is not lost', async () => {
    const page = await show(`?picked=${SALES}`)
    page.the('input[type=search]', 'Light up').focus()
    page.answers[`${LEVEL}/graph`] = { ...GRAPH, nodes: GRAPH.nodes.filter(({ id }) => id !== SALES) }
    await later(16_000)
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Light up by name')
  })
  it('an answer for filters that were left is dropped, and nothing is asked once it is left', async () => {
    let late: (value: unknown) => void = () => undefined
    const page = await show('', { [`${LEVEL}/graph`]: ({ query: q }: Asked) => (q.linked ? new Promise((resolve) => { late = resolve }) : GRAPH) })
    await page.press('Alt+W')
    await page.press('Alt+W')
    late(EMPTY)
    await settled()
    expect(headed(page)).toContain('4 artifacts')
    await page.click(page.link('Artifacts'))
    const before = page.of('/graph').length
    await later(60_000)
    expect(page.of('/graph')).toHaveLength(before)
  })
  it('a level with no artifacts says what to do next', async () => {
    const page = await show('', { [`${LEVEL}/graph`]: EMPTY })
    expect(page.the('.empty', '').textContent).toMatch(/No artifacts in acme yet.*\[\[title\]\]/)
    expect(page.the('.empty a', 'Write a document').getAttribute('href')).toBe('/l/acme/knowledge')
    expect(drawings).toEqual([]) // Cytoscape.js is not even loaded
    close()
    // and one that has only personal's says it over them
    const mine = GRAPH.nodes.filter(({ id }) => id === SNIPPETS)
    const other = await show('', { [`${LEVEL}/graph`]: { ...GRAPH, nodes: mine, links: [], counts: [{ filter: 'total', value: null, count: 1 }, { filter: 'level', value: 'personal', count: 1 }] } })
    expect(other.the('.personal-note', '').textContent).toContain('acme has no artifacts yet: these are Personal’s')
    close()
    // in an archived one nothing can be made: it says so, and offers nothing that is refused
    const old = await show('', { [`${LEVEL}/graph`]: EMPTY, '/api/start': { ...START, levels: START.levels.map((one) => ({ ...one, status: 'archived' })) } })
    expect(old.the('.empty', '').textContent).toContain('tenant unarchive acme')
    expect(old.all('.empty a')).toEqual([])
  })
  it('a failure is said with its fix, and over the last picture there was', async () => {
    const page = await show('', { [`${LEVEL}/graph`]: refused(500, 'BROKEN', 'it broke', 'Look.') })
    expect(page.the('main [role=alert]', '').textContent).toContain('BROKEN')
    page.answers[`${LEVEL}/graph`] = GRAPH
    await later(20_000)
    expect(page.all('main [role=alert]')).toEqual([])
    page.answers[`${LEVEL}/graph`] = refused(500, 'BROKEN', 'it broke', 'Look.')
    await later(20_000)
    expect(page.the('main [role=alert]', '').textContent).toContain('BROKEN')
    expect(page.all('.graph')).toHaveLength(1)
  })
  it('at personal has no filter for the level and nothing of a tenant', async () => {
    const page = await show('', {}, '', 'personal')
    expect(page.all('[aria-label=Filters] [aria-label=Level]')).toEqual([])
    expect(page.text).toContain('Personal alone: what tenants hold is not shown.')
    expect(headed(page)).toMatch(/^Personal · /)
  })
  it('one of personal’s is marked, and opens read-only in the tenant', async () => {
    const page = await show()
    drawing().opening.pressed(SNIPPETS)
    await settled()
    expect(card(page).textContent).toMatch(/Personal · read-only here/)
    expect(card(page).querySelector('.lock')).not.toBeNull()
    drawing().opening.opened(SNIPPETS)
    await later(300)
    expect(location.pathname).toBe('/l/acme/storage/scopes/personal%3Asnippets')
  })
  it('a name from the server is text everywhere on it', async () => {
    const name = `<b>x</b>${'long '.repeat(40)}`
    const page = await show('', { [`${LEVEL}/graph`]: { ...GRAPH, nodes: [node('A', { name, tags: ['<i>'] }), node('B')], links: [link('A', 'B')] } })
    drawing().opening.pressed('A')
    await settled()
    expect(page.all('main b b, main i')).toEqual([])
    expect(card(page).textContent).toContain(name.trim())
  })
})

it('Global has no graph: it says why, and each level is a way to one', async () => {
  const page = await open('/global/graph', { [`${LEVEL}/artifacts/counts`]: REAL.artifact_counts })
  expect(page.the('h1', '').textContent).toBe('No graph at Global')
  expect(page.text).toContain('the names of several tenants’ documents side by side')
  const all = REAL.artifact_counts.counts.find(({ filter }) => filter === 'total')?.artifacts
  expect(page.the('a.level', 'acme').textContent).toContain(`${all} artifacts`)
  expect(page.the('a.level', 'Personal').getAttribute('href')).toBe('/l/personal/graph')
  expect(page.text).not.toContain('sales')
  expect(page.of('/artifacts/counts').map(({ query: q }) => q)).toEqual(Array(3).fill({ status: 'all', trash: 'false' })) // as each one's graph
  expect(page.of('/graph')).toEqual([]) // which would open a session in every level
  expect(drawings).toEqual([])
})

describe('an artifact’s own graph', () => {
  const linked = artifactOf('linked')
  const artifact = (more: Answers = {}) => open(`/l/acme/artifacts/${linked.artifact.id}`, {
    [`${LEVEL}/artifacts/${linked.artifact.id}`]: linked, [`${LEVEL}/graph`]: REAL.graph.near, ...more,
  })
  const whole = (page: Page) => page.link('Open in the knowledge graph').getAttribute('href')
  it('shows its neighbours on the artifact’s page, and leads to the whole graph', async () => {
    const page = await artifact()
    expect(asked(page)).toEqual({ id: linked.artifact.id, limit: '60' })
    expect(drawing().shown[0]).toMatchObject({ nodes: REAL.graph.near.nodes.map(({ id }) => id), middle: SALES })
    expect(drawing().opening.wheel).toBe(false) // it goes on moving the page
    expect(page.the('section[aria-label=Graph] .graph-types', '').textContent).toMatch(/derived_from.*references.*supersedes/)
    expect(whole(page)).toBe(`/l/acme/graph?near=${linked.artifact.id}`)
    drawing().opening.opened(SALES) // the one whose page it is
    await settled()
    expect(location.pathname).toBe(`/l/acme/artifacts/${linked.artifact.id}`)
    drawing().opening.opened(OLD)
    await settled()
    expect(location.pathname).toBe('/l/acme/storage/scopes/old')
  })
  it('is asked for again as soon as the page has other links, and not before its time else', async () => {
    const page = await artifact()
    await later(11_000) // the page was asked again, and has the same
    expect(page.of('/graph')).toHaveLength(1)
    page.answers[`${LEVEL}/artifacts/${linked.artifact.id}`] = { ...linked, links: linked.links.slice(1) }
    await later(9500) // at 20 s; the graph's own time came at 15
    expect(page.of('/graph')).toHaveLength(3)
  })
  it('asks whether anything changed, and stays while nothing did', async () => {
    const page = await artifact({ [`${LEVEL}/graph`]: { ...REAL.graph.near, state: 'one' } })
    page.answers[`${LEVEL}/graph`] = { ...EMPTY, counts: undefined, state: 'one', unchanged: true }
    await later(16_000)
    expect(page.of('/graph').map(({ query }) => query.unless_state)).toEqual([undefined, 'one'])
    expect(page.all('.graph [role=option]')).toHaveLength(REAL.graph.near.nodes.length)
    expect(drawing().shown).toHaveLength(1)
  })
  it('gives the focus to the link under it when its last link goes, and the picture with that', async () => {
    const page = await artifact()
    page.the('.graph', '').focus()
    page.answers[`${LEVEL}/graph`] = { ...REAL.graph.near, nodes: REAL.graph.near.nodes.slice(0, 1), links: [] }
    await later(16_000)
    expect(page.text).toContain('No other artifact is linked to it yet')
    expect(document.activeElement?.textContent).toBe('Open in the knowledge graph')
  })
  it('is asked for after the page is there, whose own failure does not take the page', async () => {
    const page = await artifact({ [`${LEVEL}/graph`]: refused(500, 'BROKEN', 'no graph', 'Look.') })
    const order = page.asked.map(({ path }) => path)
    expect(order.indexOf(`${LEVEL}/graph`)).toBeGreaterThan(order.indexOf(`${LEVEL}/artifacts/${linked.artifact.id}`))
    expect(page.the('section[aria-label=Graph]', '').textContent).toContain('BROKEN')
    expect(page.the('h1', '').textContent).toBe(linked.artifact.name)
  })
  it('says that what draws it could not be loaded, and the page goes on', async () => {
    vi.spyOn(drawings, 'push').mockImplementation(() => { throw new Failure({ code: 'GRAPH_NOT_LOADED', message: 'could not be loaded', hint: 'Reload the page.' }) })
    const page = await artifact()
    expect(page.the('section[aria-label=Graph]', '').textContent).toContain('GRAPH_NOT_LOADED')
    expect(page.the('h1', '').textContent).toBe(linked.artifact.name)
  })
  it('of one with no links says how to get some, and loads nothing to draw with', async () => {
    const page = await artifact({ [`${LEVEL}/graph`]: { ...REAL.graph.near, nodes: REAL.graph.near.nodes.slice(0, 1), links: [] } })
    expect(page.the('section[aria-label=Graph]', '').textContent).toContain('No other artifact is linked to it yet')
    expect(drawings).toEqual([])
  })
  it('says how many of its neighbours it shows, when there are more', async () => {
    const counts = [{ filter: 'total', value: null, count: 301 }]
    const page = await artifact({ [`${LEVEL}/graph`]: { ...REAL.graph.near, counts } })
    expect(page.the('section[aria-label=Graph]', '').textContent).toContain('2 of its 300 neighbours show here')
  })
  it('is asked for again after a restore, and shows nothing of before when the artifact is not in it', async () => {
    const page = await artifact()
    underWay.set('acme', { what: 'backup.restore', now: { ended: false } as Started })
    page.answers[`${LEVEL}/graph`] = refused(503, 'LEVEL_BUSY', 'backup.restore has this level to itself', 'Wait.')
    await later(16_000)
    expect(page.all('[role=alert]')).toEqual([])
    expect(page.the('.note', '').textContent).toContain('Restoring acme')
    expect(page.all('section[aria-label=Graph] .graph')).toHaveLength(1)
    page.answers[`${LEVEL}/graph`] = refused(404, 'ARTIFACT_NOT_FOUND', 'no artifact has this id', 'Look.')
    underWay.clear()
    touch()
    await settled()
    expect(page.all('section[aria-label=Graph] .graph')).toEqual([])
    expect(page.the('section[aria-label=Graph]', '').textContent).not.toContain('Asking')
    expect(page.the('[role=alert]', '').textContent).toContain('ARTIFACT_NOT_FOUND')
  })
  it('says that it could not be asked for again, over the last picture there was', async () => {
    const page = await artifact()
    page.answers[`${LEVEL}/graph`] = refused(500, 'BROKEN', 'no graph', 'Look.')
    await later(16_000)
    expect(page.the('[role=alert]', '').textContent).toContain('BROKEN')
    expect(page.all('section[aria-label=Graph] .graph')).toHaveLength(1)
  })
  it('is on a task’s page too', async () => {
    const task = taskOf('waiting')
    const page = await open(`/l/acme/tasks/${task.id}`, { [`${LEVEL}/tasks/${task.id}`]: task, [`${LEVEL}/graph`]: REAL.graph.near })
    expect(asked(page)).toEqual({ id: task.id, limit: '60' })
    expect(whole(page)).toBe(`/l/acme/graph?near=${task.id}`)
    expect(drawings).toHaveLength(1)
  })
  it('is a panel of a document’s page, asked for when it is opened', async () => {
    const { document: doc } = REAL.documents
    const page = await open(`/l/acme/documents/${doc.id}`, {
      [`${LEVEL}/documents/${doc.id}`]: doc, [`${LEVEL}/documents/words`]: REAL.documents.words, [`${LEVEL}/graph`]: REAL.graph.near,
      [`${LEVEL}/artifacts/${doc.id}`]: { ...linked, artifact: { ...linked.artifact, id: doc.id, type: 'document' } },
    })
    expect(page.of('/graph')).toEqual([])
    await page.press('Alt+O')
    await settled()
    expect(asked(page)).toEqual({ id: doc.id, limit: '60' })
    expect(drawings).toHaveLength(1)
    await later(16_000) // the same answer: it is not drawn again, and takes no focus
    expect(drawing().shown).toHaveLength(1)
    expect(document.activeElement?.className).not.toBe('graph')
    await page.press('Alt+B')
    expect(drawing().closed).toBe(true)
    const before = page.of('/graph').length
    await later(60_000)
    expect(page.of('/graph')).toHaveLength(before)
  })
})
