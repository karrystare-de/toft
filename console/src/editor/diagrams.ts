// The Mermaid diagrams of a text, each drawn under its own lines as they are typed. The picture is
// a picture: an `img` with all of it in its address, so nothing that a text says runs, is a link or
// is asked of another computer. What is wrong with a diagram is said under it, with the last
// picture there was; the text is never touched.
import { type EditorState, type Extension, StateEffect, StateField } from '@codemirror/state'
import { Decoration, type DecorationSet, EditorView, type PluginValue, ViewPlugin, type ViewUpdate, WidgetType } from '@codemirror/view'
import { watch } from 'vue'
import { draw, type Drawn, drawnBefore, type Picture } from '../diagrams/draw'
import { isDark } from '../look'
import { isThere } from '../recognise'
import { visible } from '../text'
import { type Fence, isHeading, partsOf } from './sections'

const LANGUAGE = 'mermaid'
const PAUSE = 400 // ms without typing, before the text is looked through
const MOST = 50 // pictures in one text
const AGAIN = 10_000 // ms before what could not be drawn just now is tried a third time; then twice as long, each time
const SMALLEST = 0.6 // of its size: a wider one than fits is not made smaller, and scrolls

interface Shown {
  picture: Picture | null
  /** What the picture is of an earlier text of: what is typed now has a fault, or is not drawn yet. */
  old: boolean
  said: string[]
  under: string
}

class Diagram extends WidgetType {
  readonly shown: Shown
  readonly isDark = isDark.value

  constructor(shown: Shown) {
    super()
    this.shown = shown
  }

  override eq({ shown, isDark: its }: Diagram): boolean {
    const { picture, old, said, under } = this.shown
    return its === this.isDark && shown.picture?.src === picture?.src && shown.old === old && shown.under === under && shown.said.join('\n') === said.join('\n')
  }

  override toDOM(view: EditorView): HTMLElement {
    const { picture, old, said, under } = this.shown
    const place = document.createElement('div')
    place.className = 'cm-diagram'
    const box = place.appendChild(document.createElement('div'))
    if (picture) {
      const drawing = box.appendChild(document.createElement('div'))
      drawing.className = old ? 'is-old' : ''
      const image = drawing.appendChild(imageOf(picture, picture.src))
      image.alt = `${under ? `${visible(under)}: ` : ''}${old ? 'the last drawing' : 'a drawing'} of the ${picture.kind} that is written above`
      image.onload = () => view.requestMeasure()
      image.onerror = () => { drawing.replaceWith(line('The browser can’t show this drawing. Its text is kept.')) }
      // the dark one lies over it. The light one is there all the same: paper shows it, and who copies or saves
      // the picture gets it, as neither has the dark ground
      if (this.isDark && picture.dark) drawing.append(Object.assign(imageOf(picture, picture.dark), { className: 'is-dark' }))
    }
    box.append(...said.map(line))
    // it is no text: a cursor in it is nowhere, and what is typed then would be lost. So a press on
    // it puts the cursor behind the diagram's own text. Of its words some can be picked, to copy.
    const behind = () => {
      view.dispatch({ selection: { anchor: view.posAtDOM(place) }, userEvent: 'select.pointer' })
      view.focus()
    }
    place.addEventListener('mousedown', (event) => {
      if (event.button !== 0 || (event.target as Element).closest('p')) return
      event.preventDefault() // else a selection begins in it
      behind()
    })
    place.addEventListener('click', () => { if ((view.root as Document).getSelection?.()?.isCollapsed ?? true) behind() })
    return place
  }

  override get estimatedHeight(): number {
    return (this.shown.picture?.height ?? 0) + 24 * this.shown.said.length + 16
  }
}
function imageOf({ width, height }: Picture, src: string): HTMLImageElement {
  const image = Object.assign(document.createElement('img'), { width, height, alt: '' })
  image.src = src
  image.style.minWidth = `${Math.round(width * SMALLEST)}px`
  return image
}
function line(said: string): HTMLElement {
  const words = document.createElement('p')
  words.textContent = visible(said)
  return words
}

const shows = StateEffect.define<DecorationSet>()
const pictures = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(was, { changes, docChanged, effects, newDoc }) {
    const now = effects.find((effect) => effect.is(shows))
    if (now) return now.value as DecorationSet
    // the lines after one may have come to be one with it: a picture stands under a whole line
    return docChanged ? was.map(changes).update({ filter: (at) => newDoc.lineAt(at).to === at }) : was
  },
  provide: (field) => EditorView.decorations.from(field),
})
/** What shows under the line that ends at `at`. */
function shownAt(state: EditorState, at: number): Shown | null {
  let found: Shown | null = null
  state.field(pictures).between(at, at, (_from, _to, { spec }) => { found = (spec.widget as Diagram).shown })
  return found
}

class Drawer implements PluginValue {
  private readonly view: EditorView
  private timer: number | undefined
  private asked = new Map<string, AbortController>()
  /** Of the diagrams there are. One that was drawn before is known without being asked for. */
  private answers = new Map<string, Drawn>()
  /** Of those that could not be drawn just now: how often each was tried, and from when on it is again. */
  private later = new Map<string, { times: number; from: number }>()
  private typed = false // since the text was last looked through
  /** What could not be drawn while the console was away is, as soon as it is back. */
  private readonly unwatch = watch(isThere, (is) => { if (is) for (const text of [...this.later.keys()]) this.ask(text) })
  private readonly unlook = watch(isDark, () => this.look())

  constructor(view: EditorView) {
    this.view = view
    this.soon(0)
  }

  update({ docChanged }: ViewUpdate): void {
    if (!docChanged) return
    this.typed = true
    this.soon(PAUSE)
  }

  destroy(): void {
    clearTimeout(this.timer)
    this.unwatch()
    this.unlook()
    for (const [, one] of this.asked) one.abort()
  }

  private soon(pause: number): void {
    clearTimeout(this.timer)
    this.timer = window.setTimeout(() => this.look(), pause)
  }

  /** Look the text through: what is drawn already shows at once, and the rest is asked for. */
  private look(): void {
    const { state } = this.view
    const found: Fence[] = []
    let more = 0
    for (const part of partsOf(state.doc.iterLines(), LANGUAGE)) {
      if (isHeading(part) || part.language !== LANGUAGE) continue
      if (found.length < MOST) found.push(part)
      else more += 1
    }
    if (!found.length && !state.field(pictures).size) return
    const texts = new Set(found.map(({ text }) => text))
    for (const [text, one] of this.asked) if (!texts.has(text)) { one.abort(); this.asked.delete(text) }
    for (const text of this.answers.keys()) if (!texts.has(text)) { this.answers.delete(text); this.later.delete(text) }
    const set = found.map((one, at) => {
      const shown = this.shownOf(one)
      if (more && at === MOST - 1) shown.said.push(`Only the first ${MOST} diagrams of a document are drawn: ${more} more follow.`)
      // in the fence's last line, not a block between two: CodeMirror 6.44.5 loses the line break
      // behind such a block when it reads a typed letter back from the page
      return Decoration.widget({ widget: new Diagram(shown), side: 1 }).range(one.to)
    })
    this.view.dispatch({ effects: shows.of(Decoration.set(set)) })
    // after those that are asked for the first time: one that takes long holds up all behind it
    if (this.typed) for (const [text, { from }] of this.later) if (Date.now() >= from) this.ask(text)
    this.typed = false
  }

  private shownOf({ text, to, under }: Fence): Shown {
    const last = shownAt(this.view.state, to)
    const picture = last?.picture ?? null
    const answer = this.answers.get(text) ?? drawnBefore(text)
    if (answer && !('fault' in answer)) return { picture: answer, old: false, said: [...answer.said], under }
    if (answer) return { picture, old: true, said: [answer.line === undefined ? answer.fault : `Line ${answer.line}: ${answer.fault}`], under }
    this.ask(text)
    return picture ? { picture, old: last?.old ?? true, said: last?.said ?? [], under } : { picture, old: false, said: ['Drawing it…'], under }
  }

  private ask(text: string): void {
    if (this.asked.has(text)) return
    const asked = new AbortController()
    this.asked.set(text, asked)
    void draw(text, asked.signal).then((answer) => {
      this.asked.delete(text)
      this.answers.set(text, answer)
      if ('fault' in answer && answer.passing) {
        const times = (this.later.get(text)?.times ?? 0) + 1
        this.later.set(text, { times, from: times < 2 ? 0 : Date.now() + AGAIN * 2 ** (times - 2) })
      } else this.later.delete(text)
      this.soon(0)
    })
  }
}

export const diagrams = (): Extension => [pictures, ViewPlugin.define((view) => new Drawer(view))]
