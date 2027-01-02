// A document on paper, or as the PDF that the browser's print dialog saves: its title, what it is, and
// all of its text, laid out to be read (`editor/reading.ts`). It is put into the page as it is printed,
// where only paper shows it (`style.css`), and goes again after. More prints it once its pictures are
// there. The browser's own Ctrl+P waits for nobody: then a picture that was not loaded yet is there by
// its name, and the page says so after.
import { onBeforeUnmount, onMounted } from 'vue'
import { inLevel, post } from '../../api'
import { draw, type Drawn, drawnBefore } from '../../diagrams/draw'
import type { Pictures, Read } from '../../editor/reading'
import { labelOf } from '../../levels'
import { awayFrom, NAMES_NOTHING, nextAct, tell } from '../../notices'
import { onceSure } from '../../recognise'
import { visible } from '../../text'
import { midnight, momentsIn } from '../../time'
import { bareOf, briefly, inPlaceOf, type Shown } from '../library/shapes'
import type { Keeper } from './keeper'
import { part } from './parts'
import type { Document } from './shapes'

const AT_ONCE = 200 // links of one question, as many as the server takes
const SAID = 1000 // ms after which the reader hears what it waits for
const MOST = 20_000 // ms for all pictures: what is not there by then is on the paper by its name

/** What the page has of the `![[links]]` of a text: what each shows, and the pictures that it showed, by
 * the ids of their files. */
export interface Seen { shown: Map<string, Shown | null>; pictures: Map<string, HTMLImageElement> }
export const nothingSeen = (): Seen => ({ shown: new Map(), pictures: new Map() })
interface Page {
  keeper: () => Keeper
  title: () => string
  document: () => Document | null | undefined
  /** All of the text as it is read; null while it is not open. */
  read: (by: Pictures) => Read | null
  seen: Seen
  /** Whether the browser's own Print means this text, of those that are open. */
  isMeant: () => boolean
}
interface Paper {
  element: HTMLElement
  ready: Promise<unknown>
  /** The places of the pictures that are not there. */
  without: Set<HTMLElement>
  ends: AbortController
  /** `waiting` for its pictures; `open`: its dialog is asked for now; `left`: that was opened, and nobody said
   * yet that it was closed. */
  phase: 'waiting' | 'open' | 'left'
  /** The browser's word that it prints, for one that was made for that. */
  asked?: Event
  /** What the page is called, and the paper, once it is printed. */
  names?: { page: string; paper: string }
  level: string
  title: string
  done: () => void
}
/** Those of all texts that are open, side by side: the last alone is in the page, and is printed. */
const papers: Paper[] = []
function onlyTheLast(): void {
  papers.forEach(({ element }) => { element.remove() })
  const last = papers.at(-1)
  if (last) window.document.body.append(last.element)
}
/** Those whose dialog is closed by now, though the browser did not say so. */
const leave = (now?: Event) => { for (const one of papers.filter(({ phase, asked }) => phase === 'left' && (!now || asked !== now))) one.done() }

export function usePrinting({ keeper, title, document: of, read, seen, isMeant }: Page): { print: () => Promise<void> } {
  let paper: Paper | null = null

  function put(known: Seen, asked?: Event): Paper | null {
    const ends = new AbortController()
    const pictures = picturesFor(keeper(), known, ends.signal)
    const its = read(pictures.by)
    if (!its) return null
    const { text, notes } = its
    const element = part('div')
    element.className = 'printed'
    const [first] = text.children
    const isSaid = first?.tagName === 'H1' && first.textContent?.trim() === visible(title()).trim()
    const about = part('p', aboutOf(of(), keeper()), ...notes.flatMap((note) => [part('br'), note]))
    about.className = 'printed-about'
    element.append(...(isSaid ? [first] : [part('h1', visible(title()))]), about, text)
    paper = { element, ready: pictures.ready(), without: pictures.without, ends, phase: asked ? 'left' : 'waiting', asked, level: keeper().level, title: visible(title()), done }
    papers.push(paper)
    onlyTheLast()
    return paper
  }
  /** Call the page after the document: a browser gives a PDF that name. */
  function name(): void {
    if (!paper || paper.names) return
    paper.names = { page: window.document.title, paper: paper.title }
    window.document.title = paper.names.paper
  }
  function done(): void {
    if (!paper) return
    paper.ends.abort()
    papers.splice(papers.indexOf(paper), 1)
    paper.element.remove()
    onlyTheLast()
    if (window.document.title === paper.names?.paper) window.document.title = paper.names.page
    paper = null
  }
  async function print(): Promise<void> {
    if (paper?.phase === 'waiting') return
    leave()
    const first = papers.find(({ phase }) => phase === 'waiting')
    if (first) return tell(`${briefly(first.title)} is about to be printed: print this one after it.`, { on: awayFrom(first.level, 'a document is about to be printed. Print this one after it.') })
    const mine = put(nothingSeen())
    if (!mine) return tell('The text is not open yet: print it once it shows.')
    const timers = [
      window.setTimeout(() => tell(`Getting the pictures of ${briefly(mine.title)} for the paper…`, { on: awayFrom(mine.level, 'a document waits for its pictures before it is printed.') }), SAID),
      window.setTimeout(() => mine.ends.abort(), MOST),
    ]
    await mine.ready
    timers.forEach(clearTimeout)
    if (paper !== mine) return // its page was left
    mine.phase = 'open'
    name()
    window.print()
    mine.phase = 'left'
  }

  // the browser prints: what More asked for, else the text that the reader is in. One that waits for its
  // pictures meanwhile waits on
  const before = (event: Event) => {
    leave(event)
    if (!isMeant() || papers.some(({ phase }) => phase === 'open')) return
    if (!paper) put(seen, event)
    name()
  }
  const after = () => {
    if (!paper?.names) return // it was not that one
    const missing = paper.without.size
    done()
    const [are, their, they] = missing === 1 ? ['1 picture is', 'its name', 'it was'] : [`${missing} pictures are`, 'their names', 'they were']
    if (missing) tell(`On the paper ${are} there by ${their} only: ${they} not loaded.`, { act: nextAct('Print it again', print), on: NAMES_NOTHING })
  }
  onMounted(() => {
    window.addEventListener('beforeprint', before)
    window.addEventListener('afterprint', after)
  })
  onBeforeUnmount(() => {
    window.removeEventListener('beforeprint', before)
    window.removeEventListener('afterprint', after)
    done()
  })
  return { print }
}

/** `decision · status accepted · acme · version 3 · changed 2026-12-21`. */
function aboutOf(document: Document | null | undefined, { level, state }: Keeper): string {
  const since = state.draft || state.phase !== 'kept' ? ' and what was typed since' : ''
  return visible([
    ...(document ? [document.kind, ...Object.entries({ ...document.fields, ...document.own_fields }).map(([field, value]) => `${field} ${value}`)] : []),
    labelOf(document?.level === 'personal' ? 'personal' : level),
    ...(document && document.status !== 'active' ? [document.status] : []),
    state.latest ? `version ${state.latest}${since}` : 'no version yet',
    ...(document ? [`changed ${midnight(new Date(document.updated_at))}`] : []),
  ].join(' · '))
}

/** What draws the pictures of a text. Each place has the words of its picture until that is there. */
function picturesFor({ level, id }: Keeper, known: Seen, signal: AbortSignal) {
  const without = new Set<HTMLElement>()
  const places = new Map<string, HTMLElement[]>() // by the link
  const drawing: Promise<void>[] = []
  const to = async (place: HTMLElement, drawn: Promise<void>) => { await drawn; if (!signal.aborted) without.delete(place) }
  const by: Pictures = {
    shows(link) {
      const place = part('span', visible(link.slice(3, -2)))
      place.className = 'names'
      without.add(place)
      places.set(link, [...places.get(link) ?? [], place])
      return place
    },
    draws(text) {
      const place = part('figure', part('pre', part('code', visible(text))))
      without.add(place)
      const before = drawnBefore(text)
      drawing.push(to(place, before ? drawnIn(place, before, signal) : Promise.race([draw(text, signal), ended(signal)]).then((drawn) => drawn ? drawnIn(place, drawn, signal) : undefined)))
      return place
    },
  }
  const show = (link: string, shown: Shown | null) => (places.get(link) ?? []).map((place) => to(place, shownIn(place, level, shown, known.pictures, signal)))
  async function ask(links: string[]): Promise<void> {
    const { shown } = await post<{ shown: Record<string, Shown | null> }>(inLevel(level, 'documents', id, 'shown'), { links }, { signal })
    await Promise.all(links.flatMap((link) => show(link, shown[link] ?? null)))
  }
  function ready(): Promise<unknown> {
    const links = [...places.keys()]
    const rest = links.filter((link) => !known.shown.has(link))
    const asked = Array.from({ length: Math.ceil(rest.length / AT_ONCE) }, (_, at) => ask(rest.slice(at * AT_ONCE, (at + 1) * AT_ONCE)))
    return Promise.allSettled([...drawing, ...asked, ...links.filter((link) => known.shown.has(link)).flatMap((link) => show(link, known.shown.get(link) ?? null))])
  }
  return { by, without, ready }
}
async function shownIn(place: HTMLElement, level: string, shown: Shown | null, pictures: Seen['pictures'], signal: AbortSignal): Promise<void> {
  if (!shown) return place.append(' (nothing has that name)')
  const { id, title, is, kind, type, size, preset } = shown
  const name = visible(bareOf(title))
  if (is === 'preset') return place.replaceChildren(`Preset ${name}${preset?.operation ? ` (${visible(preset.operation)})` : ''}`)
  if (is !== 'library_file') return place.replaceChildren(name)
  // the day itself: on paper `tomorrow` is wrong a day later
  const out = momentsIn(inPlaceOf(shown)).map((words, at) => (at % 2 ? midnight(new Date(words)) : words)).join('')
  place.replaceChildren(out || `${name} (${visible(type ?? '')} · ${size})`)
  if (out || kind !== 'image') return
  const had = pictures.get(id)
  if (had?.naturalWidth) return place.replaceChildren(copyOf(had, name))
  await Promise.race([onceSure(), ended(signal)])
  if (signal.aborted) return // it did not prove itself
  await pictureIn(place, { alt: name, src: inLevel(level, 'library', id, 'file') }, signal)
}
async function drawnIn(place: HTMLElement, drawn: Drawn, signal: AbortSignal): Promise<void> {
  if ('fault' in drawn) return place.append(part('p', visible(`Not drawn: ${drawn.line === undefined ? '' : `line ${drawn.line}: `}${drawn.fault}`)))
  const { kind, width, height, src } = drawn
  await pictureIn(place, { alt: `a drawing of the ${kind}`, width, height, src }, signal)
}
/** A picture that the page shows, once more: with no address, as a browser that prints waits for no proof. */
function copyOf(picture: HTMLImageElement, name: string): HTMLCanvasElement {
  const copy = window.document.createElement('canvas')
  Object.assign(copy, { width: picture.naturalWidth, height: picture.naturalHeight })
  copy.setAttribute('role', 'img')
  copy.setAttribute('aria-label', name)
  copy.getContext('2d')?.drawImage(picture, 0, 0)
  return copy
}
/** Have the picture in the place of its words, once the browser has it: a drawing that it showed before, at once. */
async function pictureIn(place: HTMLElement, about: Partial<HTMLImageElement>, signal: AbortSignal): Promise<void> {
  const picture = window.document.createElement('img')
  const isThere = await new Promise<boolean>((done) => {
    void ended(signal).then(() => done(false))
    picture.addEventListener('load', () => done(true))
    picture.addEventListener('error', () => done(false))
    Object.assign(picture, about)
    if (picture.complete && picture.naturalWidth) done(true)
  })
  if (isThere) place.replaceChildren(picture)
}
/** Once nobody waits any longer. */
const ended = (signal: AbortSignal): Promise<null> => new Promise((over) => {
  if (signal.aborted) over(null)
  else signal.addEventListener('abort', () => over(null))
})
