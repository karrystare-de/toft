// A look at what a `[[link]]` leads to, over the text: when the pointer rests on one, and with
// Ctrl+Shift+Enter for the one that the cursor is in. What it says is the page's to ask for.
//
// It takes nothing from who writes: it has no focus, it closes with the next letter and with each step of
// the cursor, and it is not over the line that is written in. A finger, which rests on nothing, opens none.
import { Facet, Prec, StateEffect, StateField } from '@codemirror/state'
import { EditorView, keymap, showTooltip, type Tooltip, type TooltipView, ViewPlugin, type ViewUpdate } from '@codemirror/view'
import { visible } from '../text'
import { type Link, linkOf, linksIn } from './links'

export interface Look {
  title: string
  /** What it is, in a few words. */
  about: string
  /** Its first lines; '' for none. */
  text: string
  /** Whether they are code. */
  code: boolean
  /** What else is to know, as that it is in the trash. */
  note: string
  /** Whether there is nothing to open: a click does nothing then. */
  nowhere?: boolean
}
/** What the page does for it. */
export interface Peeks {
  /** What `link` leads to (`Link.link`); null when there is nothing to say of such a one. */
  look: (link: string, signal: AbortSignal) => Promise<Look | null>
  /** Hears whether one shows: the page has an Esc for it, too, when the focus is not in the text. */
  shows: (is: boolean) => void
  /** Called with the key, in a link that has none, or outside of all (null). */
  none?: (link: string | null) => void
  /** Open the link, as one is clicked. */
  open?: (link: string) => void
}
interface Open extends Pick<Link, 'from' | 'link'> {
  look: Look
  /** Over its line: the one under it is written in. */
  above: boolean
  /** Opened with the key: it stays wherever the pointer goes. */
  byKey: boolean
}
const RESTS = 400 // ms that the pointer stays on a link before it is asked for
const LEAVES = 200 // ms from the link to the preview, or back
const OPENS = 'A click opens it, as Ctrl+click on the link does and Ctrl+Enter in it.'

const page = Facet.define<Peeks, Peeks | null>({ combine: ([first = null]) => first })
const shows = StateEffect.define<Open | null>()
const shown = StateField.define<Open | null>({
  create: () => null,
  update: (was, { docChanged, selection, effects }) => effects.reduce((now, effect) => (effect.is(shows) ? effect.value : now), docChanged || selection ? null : was),
  provide: (field) => showTooltip.from(field, (now) => now && { pos: now.from, above: now.above, create: drawn(now) } satisfies Tooltip),
})

const drawn = ({ look, link }: Open) => (view: EditorView): TooltipView => {
  const box = document.createElement('div')
  box.className = 'cm-peek'
  box.setAttribute('role', 'tooltip')
  const say = (tag: string, words: string, name: string) => {
    if (!words) return
    const part = box.appendChild(document.createElement(tag))
    part.className = name
    part.textContent = visible(words)
  }
  say('strong', look.title, 'is-title')
  say('span', look.about, 'is-about')
  say('pre', look.text, look.code ? 'is-code' : 'is-text')
  say('span', look.note, 'is-note')
  if (!look.nowhere) say('span', OPENS, 'is-foot')
  const pointer = view.plugin(pointing)
  box.addEventListener('pointerenter', () => { pointer?.stays() })
  box.addEventListener('pointerleave', () => { pointer?.leaves() })
  box.addEventListener('mousedown', (event) => { event.preventDefault() }) // the text keeps the focus
  if (look.nowhere) box.classList.add('is-nowhere')
  else box.addEventListener('click', () => {
    unpeek(view)
    view.state.facet(page)?.open?.(link)
  })
  return { dom: box }
}
/** All of it in a line, for a screen reader. */
const inALine = ({ title, about, note, text }: Look): string =>
  visible([`${title}, ${about}.`, note, text].filter(Boolean).join(' ')).replace(/\s+/g, ' ')

/** Whether `at` is in a line under that of `other`, or in one row under its of a line that has several. */
function isUnder(view: EditorView, at: number, other: number): boolean {
  const { doc } = view.state
  return doc.lineAt(at).from > doc.lineAt(other).from || (view.coordsAtPos(at)?.top ?? 0) > (view.coordsAtPos(other)?.top ?? 0) + 1
}

const pointing = ViewPlugin.define((view) => {
  let timer: number | undefined
  let going: AbortController | undefined
  let at: number | null = null // the start of the link that the pointer is on
  const stop = () => {
    clearTimeout(timer)
    going?.abort()
  }
  const now = () => view.state.field(shown)
  async function ask({ from, link }: Link, byKey: boolean): Promise<void> {
    const peeks = view.state.facet(page)
    if (!peeks) return
    stop()
    const { signal } = going = new AbortController()
    const look = await peeks.look(link, signal)
    if (signal.aborted) return
    if (!look) return byKey ? peeks.none?.(link) : undefined
    const above = view.hasFocus && isUnder(view, view.state.selection.main.head, from)
    view.dispatch({ effects: [shows.of({ from, link, look, above, byKey }), ...(byKey ? [EditorView.announce.of(inALine(look))] : [])] })
  }
  return {
    ask,
    stop,
    stays() { clearTimeout(timer) },
    leaves() {
      clearTimeout(timer)
      if (now()?.byKey) return
      if (now()) timer = window.setTimeout(() => { unpeek(view) }, LEAVES)
      else stop()
    },
    move(event: PointerEvent) {
      if (event.pointerType === 'touch') return
      const link = linkOf(event.target, view)
      if (link?.from === at) return // it goes on resting, or is still on none
      at = link?.from ?? null
      if (!link) return this.leaves()
      if (now()?.from === at) return this.stays() // back from the preview
      stop()
      timer = window.setTimeout(() => { void ask(link, false) }, RESTS)
    },
    out() {
      at = null
      this.leaves()
    },
    update({ docChanged, selectionSet, state, startState }: ViewUpdate) {
      if (docChanged || selectionSet) stop()
      const is = !!state.field(shown)
      if (is !== !!startState.field(shown)) state.facet(page)?.shows(is)
    },
    destroy() {
      stop()
      if (now()) view.state.facet(page)?.shows(false)
    },
  }
}, { eventObservers: { pointermove(event) { this.move(event) }, pointerleave() { this.out() } } })

/** Close it; false when none is open. */
export function unpeek(view: EditorView): boolean {
  view.plugin(pointing)?.stop()
  if (!view.state.field(shown, false)) return false
  view.dispatch({ effects: shows.of(null) })
  return true
}
function peek(view: EditorView): boolean {
  if (unpeek(view)) return true
  const { head } = view.state.selection.main
  const [link] = linksIn(view.state, head, head)
  if (link) void view.plugin(pointing)?.ask(link, true)
  else view.state.facet(page)?.none?.(null)
  return true
}

/** `peeks`: what the page asks for and hears. */
export const peeking = (peeks: Peeks) => [
  page.of(peeks), shown, pointing, Prec.highest(keymap.of([{ key: 'Mod-Shift-Enter', run: peek }, { key: 'Escape', run: unpeek }])),
]
