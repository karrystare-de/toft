// The drawing itself, with Cytoscape.js: the only file that imports it, and it is loaded with the
// first graph (`load.ts`). The names are written over it by this file, in a canvas of its own:
// Cytoscape would write each one, over each other, and smaller the further out one is.
import cytoscape, { type Core, type StylesheetJson } from 'cytoscape'
import { valueOf } from '../colours'
import type { Places, Point } from './layout'
import { degreesOf, type Lit } from './lit'
import { besideName, calledOf, colourOf, isRound, lineOf, nameOf, sizeOf } from './look'
import { type Box, directionOf, fitting, shortened } from './names'
import type { GraphLink, GraphNode } from './shapes'
import { visible } from '../text'

const PALE = 0.25
const LINE = 14 // px between two lines of a name
const AROUND = 44 // px left free around a picture that is all in sight
const RING = 8 // what its border and its ring add around the sign of the picked one
const CLOSEST = 1.25 // how large a small picture is shown, at most

/** What Cytoscape draws by. It takes no name of a colour, so it gets their values. */
const styleOf = (valueOf: (name: string) => string): StylesheetJson => [
  { selector: 'core', style: { 'active-bg-opacity': 0, 'selection-box-opacity': 0 } as never },
  {
    selector: 'node',
    style: {
      width: 'data(size)', height: 'data(size)', shape: 'round-rectangle', 'background-color': 'data(colour)',
      'border-width': 2, 'border-color': valueOf('--paper'), 'overlay-opacity': 0,
    },
  },
  { selector: '.round', style: { shape: 'ellipse' } },
  { selector: '.personal', style: { 'border-width': 4, 'border-style': 'double', 'border-color': valueOf('--kind-purple') } },
  { selector: '.away', style: { 'background-opacity': 0.25, 'border-width': 2, 'border-style': 'dashed', 'border-color': valueOf('--muted') } },
  { selector: '.middle', style: { 'border-width': 3, 'border-style': 'solid', 'border-color': valueOf('--ink') } },
  {
    selector: 'edge',
    style: {
      width: 1.5, 'line-color': 'data(colour)', 'curve-style': 'bezier', 'control-point-step-size': 26, 'overlay-opacity': 0,
      'target-arrow-shape': 'triangle', 'target-arrow-color': 'data(colour)', 'arrow-scale': 0.8,
    },
  },
  { selector: '.dashed', style: { 'line-style': 'dashed' } },
  { selector: '.dotted', style: { 'line-style': 'dotted' } },
  { selector: 'node.pale', style: { opacity: PALE } },
  { selector: 'edge.pale', style: { opacity: 0.12 } },
  { selector: 'edge.lit', style: { width: 2.5 } },
  { selector: 'node.picked', style: { opacity: 1, 'z-index': 1, 'border-width': 4, 'border-style': 'solid', 'border-color': valueOf('--ink'), 'outline-width': 3, 'outline-color': valueOf('--accent-line'), 'outline-offset': 2 } },
]

export interface Opening {
  /** Where the picture is, and the canvas over it that its names are written on. */
  box: HTMLElement
  names: HTMLCanvasElement
  isDark: boolean
  /** Whether the wheel zooms: elsewhere it goes on moving the page. */
  wheel: boolean
  /** One was pressed; null: the ground between them. */
  pressed: (id: string | null) => void
  opened: (id: string) => void
  /** The mouse is over one, or over none any more. */
  over: (id: string | null) => void
  zoomed: (scale: number) => void
  /** What the mouse is told of the one it is over. */
  tip: (id: string) => string
}
export interface Drawing {
  /** Draw these, all in sight when it is `anew` or its reader has not moved it. */
  show: (nodes: readonly GraphNode[], links: readonly GraphLink[], places: Places, middle: string | null, anew: boolean) => void
  /** Have the colours of the other look, all else as it is: right away, as paper waits for no frame. */
  recolour: (isDark: boolean) => void
  /** Let some stand out, and mark the one that is picked. */
  light: (lit: Lit | null, picked: string | null, over: string | null) => void
  /** Closer by `times`, or further away. */
  zoom: (times: number) => void
  /** All of it in sight. */
  fit: () => void
  /** Move no more than it takes to see `id`. */
  reveal: (id: string) => void
  close: () => void
}

/** A name with what has to be said `under` it, and the `kind` that is said there too when there is room. */
interface Named { id: string; text: string; under: string; kind: string; direction: 'rtl' | 'ltr'; at: Point; below: number; width: number; kindWidth: number }
interface Said extends Box { say: () => void; more?: Said }

/** Cytoscape writes a `<style>` in the page when there is no element with this id, and the console's
 * Content-Security-Policy refuses one. All it says is in style.css (`.graph-drawn`). */
const ITS_STYLE = '__________cytoscape_stylesheet'
function keepItsStyleOut(): void {
  if (document.getElementById(ITS_STYLE)) return
  const there = document.createElement('meta')
  there.id = ITS_STYLE
  document.head.append(there)
}

/** Do what Cytoscape does with the browser's next frame, as paper waits for none: it has no word of its own
 * for that (`startRenderLoop` in its 3.35). */
function drawAtOnce(cy: Core): void {
  const its = (cy as unknown as { renderer: () => { beforeRenderCallbacks: { fn: (willDraw: boolean, at: number) => void }[]; render: () => void } }).renderer()
  for (const { fn } of its.beforeRenderCallbacks) fn(true, performance.now())
  its.render()
}

export function openDrawing({ box, names, isDark, wheel, pressed, opened, over, zoomed, tip }: Opening): Drawing {
  keepItsStyleOut()
  let values = new Map<string, string>()
  let dark = isDark
  const drawnIn = (name: string): string => {
    const value = values.get(name) ?? valueOf(name, dark)
    values.set(name, value)
    return value
  }
  const cy = cytoscape({
    container: box, style: styleOf(drawnIn), layout: { name: 'preset' }, minZoom: 0.05, maxZoom: 3, autoungrabify: true, autounselectify: true,
    boxSelectionEnabled: false, userZoomingEnabled: wheel,
  })
  const pen = names.getContext('2d')
  const font = getComputedStyle(names).fontFamily
  let named: Named[] = []
  let types = new Map<string, { link: GraphLink; text: string }>()
  let lit: Lit | null = null
  let picked: string | null = null
  let under: string | null = null // the mouse
  let moved = false

  // the browser's own zoom, which a reader may need, stays the browser's
  const leaveZoom = (event: WheelEvent) => { if (event.ctrlKey) event.stopPropagation() }
  box.parentElement?.addEventListener('wheel', leaveZoom, { capture: true, passive: true })

  cy.on('tap', (event) => pressed(event.target === cy || !event.target.isNode() ? null : event.target.id()))
  cy.on('dbltap', 'node', (event) => opened(event.target.id()))
  cy.on('mouseover', 'node', (event) => over(event.target.id()))
  cy.on('mouseout', 'node', () => over(null))
  cy.on('dragpan scrollzoom pinchzoom', () => { moved = true })
  cy.on('zoom', () => zoomed(cy.zoom()))
  cy.on('render', write)
  cy.on('resize', () => { if (!moved && !cy.destroyed()) fit() }) // it may say so after it was closed

  function fit(): void {
    moved = false
    if (!cy.nodes().length) return
    cy.fit(undefined, AROUND)
    if (cy.zoom() > CLOSEST) {
      cy.zoom(CLOSEST)
      cy.center()
    }
  }

  /** The names that have room now, that of the picked one first and none on its sign, then those that
   * stand out and those with the most links; and with the room that is left what kind each is. */
  function write(): void {
    if (!pen) return
    const [width, height, dots] = [box.clientWidth, box.clientHeight, window.devicePixelRatio || 1]
    if (names.width !== Math.round(width * dots) || names.height !== Math.round(height * dots)) {
      names.width = Math.round(width * dots)
      names.height = Math.round(height * dots)
    }
    pen.setTransform(dots, 0, 0, dots, 0, 0)
    pen.clearRect(0, 0, width, height)
    pen.textAlign = 'center'
    pen.textBaseline = 'top'
    pen.lineJoin = 'round'
    const [scale, pan] = [cy.zoom(), cy.pan()]
    const seen = (at: Point): Point => ({ x: at.x * scale + pan.x, y: at.y * scale + pan.y })
    const rank = ({ id }: Named) => (id === picked ? 0 : id === under ? 1 : 2)
    const boxes = (function* (): Generator<Said[]> {
      for (const one of [...named].sort((a, b) => rank(a) - rank(b))) {
        if (lit && !lit.nodes.has(one.id) && one.id !== picked) continue
        const at = seen(one.at)
        if (at.x < -100 || at.y < -40 || at.x > width + 100 || at.y > height + 10) continue
        // one near the side is whole: its name moves in
        if (at.x > 0 && at.x < width) at.x = Math.max(one.width / 2 + 4, Math.min(at.x, width - one.width / 2 - 4))
        const tall = one.under ? LINE * 2 : LINE
        const below = one.id === picked ? (one.below + RING) * scale : one.below * scale + 4
        yield [at.y + below, at.y - below - tall].map((y) => ({ // under it; or over it
          x: at.x - one.width / 2 - 4, y, width: one.width + 8, height: tall,
          say: () => {
            say(one.text, at.x, y, '--ink', one.id === picked ? 600 : 500, one.direction)
            if (one.under) say(one.under, at.x, y + LINE, '--muted', 400)
          },
          ...(one.under ? {} : { more: kindOf(one, at.x, y > at.y ? y + LINE : y - LINE) }),
        }))
      }
      if (picked === null && under === null) return
      for (const [id, { link, text }] of types) { // what the links that stand out mean
        if (!lit?.links.has(id)) continue
        const [from, to] = [places.get(link.source), places.get(link.target)]
        if (!from || !to) continue
        const at = seen({ x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 })
        const long = text.length * 6
        yield [{ x: at.x - long / 2, y: at.y - LINE / 2, width: long, height: LINE, say: () => say(text, at.x, at.y - LINE / 2, '--muted', 500) }]
      }
    })()
    const on = named.find(({ id }) => id === picked)
    const wide = on ? (on.below + RING) * scale : 0
    const [x, y] = on ? [seen(on.at).x, seen(on.at).y] : [0, 0]
    const sign = on ? [{ x: x - wide + 1, y: y - wide + 1, width: wide * 2 - 2, height: wide * 2 - 2 }] : [] // its own name is right beside it
    const written = fitting(boxes, sign)
    for (const words of [...written, ...fitting(written.flatMap(({ more }) => (more ? [[more]] : [])), [...sign, ...written])]) words.say()
  }
  /** What kind it is, in words, as a line of its own by its name. */
  function kindOf({ kind, kindWidth }: Named, x: number, y: number): Said {
    return { x: x - kindWidth / 2 - 4, y, width: kindWidth + 8, height: LINE, say: () => say(kind, x, y, '--muted', 400) }
  }
  function say(text: string, x: number, y: number, colour: string, weight: number, direction: 'rtl' | 'ltr' = 'ltr'): void {
    if (!pen) return
    pen.font = `${weight} 11.5px ${font}`
    pen.direction = direction
    pen.strokeStyle = drawnIn('--halo') // a name is read over a line too
    pen.lineWidth = 3
    pen.strokeText(text, x, y)
    pen.fillStyle = drawnIn(colour)
    pen.fillText(text, x, y)
  }

  /** Show what stands out and which one is picked; `all`: also what is pale. */
  function stand(all: boolean): void {
    cy.batch(() => {
      if (all) {
        cy.nodes().forEach((node) => { node.toggleClass('pale', !!lit && !lit.nodes.has(node.id())) })
        cy.edges().forEach((edge) => {
          const on = !!lit?.links.has(edge.id().slice('link '.length))
          edge.toggleClass('pale', !!lit && !on)
          edge.toggleClass('lit', on)
        })
      }
      cy.nodes('.picked').removeClass('picked')
      if (picked !== null) cy.getElementById(picked).addClass('picked')
    })
    box.title = under === null ? '' : tip(under)
    box.classList.toggle('over', under !== null)
    write()
  }

  /** A colour as an element has it: its value, and its name for another look. */
  const inks = (name: string) => ({ name, colour: drawnIn(name) })
  let places: Places = new Map()
  return {
    show(nodes, links, where, middle, anew) {
      places = where
      const degrees = degreesOf(links)
      const wide = (id: string) => sizeOf(degrees.get(id) ?? 0)
      if (pen) pen.font = `500 11.5px ${font}`
      named = nodes.map((node) => {
        const [text, kind] = [shortened(nameOf(node)), shortened(visible(calledOf(node)))]
        const its = [...(node.id === middle ? ['this one'] : []), ...besideName(node)]
        const beside = its.length ? [kind, ...its].join(', ') : ''
        const [width = 0, second = 0, kindWidth = 0] = [text, beside, kind].map((line) => pen?.measureText(line).width)
        return {
          id: node.id, text, under: beside, kind, direction: directionOf(text), at: places.get(node.id) ?? { x: 0, y: 0 },
          below: wide(node.id) / 2, width: Math.max(width, second), kindWidth,
        }
      }).sort((a, b) => Number(b.id === middle) - Number(a.id === middle) || (degrees.get(b.id) ?? 0) - (degrees.get(a.id) ?? 0))
      types = new Map(links.map((link) => [link.id, { link, text: link.type }]))
      cy.batch(() => {
        cy.elements().remove()
        cy.add([
          ...nodes.map((node) => ({
            group: 'nodes' as const,
            data: { id: node.id, ...inks(colourOf(calledOf(node))), size: wide(node.id) },
            position: { ...(places.get(node.id) ?? { x: 0, y: 0 }) },
            classes: [
              ...(isRound(node) ? ['round'] : []), ...(node.id.startsWith('personal:') ? ['personal'] : []),
              ...(node.status === 'active' ? [] : ['away']), ...(node.id === middle ? ['middle'] : []),
            ],
          })),
          ...links.map((link) => {
            const { colour, line } = lineOf(link.type)
            return { group: 'edges' as const, data: { id: `link ${link.id}`, source: link.source, target: link.target, ...inks(colour) }, classes: [line] }
          }),
        ])
      })
      if (anew || !moved) fit()
      stand(true) // they are new to it, each one
    },
    recolour(isDark) {
      if (isDark === dark) return
      ;[dark, values] = [isDark, new Map()]
      cy.batch(() => {
        cy.style(styleOf(drawnIn))
        cy.elements().forEach((one) => { one.data(inks(one.data('name'))) })
      })
      drawAtOnce(cy) // and the names with it (`render`)
    },
    light(now, at, mouse) {
      const same = now === lit
      ;[lit, picked, under] = [now, at, mouse]
      stand(!same)
    },
    zoom(times) {
      moved = true
      cy.zoom({ level: cy.zoom() * times, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } })
    },
    fit,
    reveal(id) {
      const at = places.get(id)
      if (!at) return
      const [scale, pan] = [cy.zoom(), cy.pan()]
      const by = (where: number, size: number) => Math.max(AROUND - where, 0) + Math.min(size - AROUND - where, 0)
      const [x, y] = [by(at.x * scale + pan.x, cy.width()), by(at.y * scale + pan.y, cy.height())]
      if (x || y) {
        moved = true
        cy.panBy({ x, y })
      }
    },
    close() {
      box.parentElement?.removeEventListener('wheel', leaveZoom, { capture: true })
      cy.destroy()
    },
  }
}
