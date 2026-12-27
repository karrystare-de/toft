// What a document's text shows with `![[name]]`: a file of the library, or in one line why it is
// not there. It is asked for the links in sight, and again now and then: a file may be renamed,
// lost or moved to the trash while the document is open.
import { onBeforeUnmount, shallowRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { inLevel, post } from '../../api'
import type { Drawn, Known } from '../../editor/embeds'
import { usePoll } from '../../poll'
import { onceSure } from '../../recognise'
import { visible } from '../../text'
import { momentsIn, when, wholeMoment } from '../../time'
import { openIn } from '../artifacts/address'
import { COLOURS, groupOf, signOf } from '../library/kinds'
import { bareOf, briefly, inPlaceOf, type Shown } from '../library/shapes'

const RESTED = 200 // ms without another change of the links in sight
const EVERY = 15_000
const AT_ONCE = 200 // links of one question, as many as the server takes

interface Page {
  level: () => string
  id: () => string
  /** The `![[links]]` in sight, each as it is written. */
  sight: () => string[]
  draw: (known: Known) => void
}
export function useEmbedded({ level, id, sight, draw }: Page): void {
  const router = useRouter()
  const known = new Map<string, Drawn>()
  const links = shallowRef<string[]>([])
  let timer: number | undefined
  watch(sight, (now) => {
    clearTimeout(timer)
    timer = window.setTimeout(() => { links.value = now.slice(0, AT_ONCE) }, RESTED)
  }, { immediate: true })
  onBeforeUnmount(() => clearTimeout(timer))

  usePoll<{ shown: Record<string, Shown | null> }>({
    ask: (signal) => (links.value.length
      ? post(inLevel(level(), 'documents', id(), 'shown'), { links: links.value }, { signal })
      : Promise.resolve({ shown: {} })),
    got({ shown }) {
      const said = Object.entries(shown)
      if (!said.length) return
      for (const [link, one] of said) known.set(link, drawnAs(level(), link, one, (to) => void router.push(to)))
      draw(new Map(known))
    },
    every: () => (links.value.length ? EVERY : null),
    key: () => links.value.join('\n'),
    whenShown: true,
  })
}

type Open = (to: string) => void
const drawnAs = (level: string, link: string, shown: Shown | null, open: Open): Drawn => ({
  same: JSON.stringify(shown ?? link),
  make: () => (shown ? showing(level, shown, open) : line(`No file of the library is called ${briefly(visible(link.slice(3, -2)))}.`)),
})
function showing(level: string, shown: Shown, open: Open): HTMLElement {
  const { id, title, is, kind, type, size, status } = shown
  const to = openIn(level, { id, type: is, kind, name: title, status })
  const page = link(to, open, '', 'Open it')
  if (is !== 'library_file') return line(`${briefly(visible(title))} is no file of the library, so nothing of it shows here. `, page)
  const out = inPlaceOf(shown)
  if (out) return line(sign(shown), part('span', ...momentsIn(out).map((words, at) => (at % 2 ? moment(words) : words)), ' ', page))
  const card = () => link(to, open, 'cm-shows-card', sign(shown), part('b', visible(bareOf(title))), part('span', `${type} · ${size}`))
  if (kind !== 'image') return card()
  const picture = Object.assign(document.createElement('img'), { alt: visible(bareOf(title)) })
  void onceSure().then(() => { picture.src = inLevel(level, 'library', id, 'file') })
  const around = link(to, open, 'cm-shows-picture', picture)
  picture.addEventListener('error', () => {
    const other = card()
    around.className = other.className
    around.replaceChildren(...other.childNodes)
  })
  return around
}

function part(tag: string, ...inside: (Node | string)[]): HTMLElement {
  const element = document.createElement(tag)
  element.append(...inside)
  return element
}
/** A moment as `TimeOf` shows it, for what is drawn without Vue. */
const moment = (at: string): HTMLElement => Object.assign(part('time', when(at)), { title: wholeMoment(at) })
function line(...inside: (Node | string)[]): HTMLElement {
  const element = part('span', ...inside)
  element.className = 'cm-shows-line'
  return element
}
/** A link that a click opens in the console. The keyboard's way is Ctrl+Enter in the `![[link]]`:
 * in the middle of a text Tab would stop at each. */
function link(to: string, open: Open, look: string, ...inside: (Node | string)[]): HTMLElement {
  const element = part('a', ...inside) as HTMLAnchorElement
  Object.assign(element, { href: to, className: look, tabIndex: -1 })
  element.addEventListener('click', (event) => {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    open(to)
  })
  return element
}
/** The sign of a file's type, as in the library (`TypeSign.vue`). */
function sign({ name, type, kind }: Shown): HTMLElement {
  const [ground, ink] = COLOURS[groupOf(name, kind)]
  const element = part('span', signOf(name))
  element.className = 'cm-shows-sign'
  element.title = visible(type ?? '')
  Object.assign(element.style, { backgroundColor: ground, color: ink })
  return element
}
