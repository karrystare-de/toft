// A list at the cursor while its reader types: how it shows, and how a screen reader hears it. The text
// keeps the focus. What is in it, and when it opens, is of those that have one (`menu.ts`, `offers.ts`).
import type { EditorState } from '@codemirror/state'
import type { EditorView, TooltipView } from '@codemirror/view'
import { marked } from '../marks'
import { visible } from '../text'

/** A row: its name, and a word about it or what it writes. `hit`: the letters it was found by (`folded`),
 * which are bold in it. */
export interface Row { name: string; sign: string; hit?: string }
export interface Listed {
  rows: readonly Row[]
  /** The one that is marked; -1 for none. */
  at: number
  /** What is said under them; '' for nothing. With no rows it is all there is. */
  foot: string
}
interface Which {
  id: string
  /** Its name, for a screen reader. */
  label: string
  now: (state: EditorState) => Listed | null
  /** Take the row at `at`, as one is clicked. */
  take: (view: EditorView, at: number) => void
}

/** Which row is marked when `by` (1 or -1) goes on from `at`. */
export const turned = (at: number, by: number, length: number): number => (at < 0 ? (by > 0 ? 0 : length - 1) : (at + by + length) % length)

/** What the text says of its list. */
export function saysOf(id: string, now: Listed | null): Record<string, string> {
  return now?.rows.length ? { 'aria-haspopup': 'listbox', 'aria-controls': id, ...(now.at >= 0 && { 'aria-activedescendant': `${id}-${now.at}` }) } : {}
}

/** A name with the letters bold that it was found by. */
function named({ name, hit }: Row): Node | string {
  if (!hit) return visible(name)
  const all = document.createElement('span')
  all.append(...marked(visible(name), [hit]).map((piece) => {
    if (!piece.hit) return piece.text
    const bold = document.createElement('b')
    bold.textContent = piece.text
    return bold
  }))
  return all
}

/** What draws it. It is one for one list: a tooltip with the same `create` at the same place is drawn anew, it stays. */
export const drawing = ({ id, label, now, take }: Which) => (view: EditorView): TooltipView => {
  const box = document.createElement('div')
  box.className = id === 'cm-menu' ? id : `cm-menu ${id}`
  box.addEventListener('mousedown', (event) => { event.preventDefault() }) // the text keeps the focus, wherever it is pressed
  const list = box.appendChild(document.createElement('div'))
  list.id = id
  list.setAttribute('role', 'listbox')
  list.setAttribute('aria-label', label)
  const foot = box.appendChild(document.createElement('div'))
  foot.className = 'cm-menu-foot'
  let drawn: Listed | null = null
  const draw = (next: Listed | null) => {
    if (!next || next === drawn) return
    const { rows, at } = next
    if (rows.length !== drawn?.rows.length || rows.some(({ name, sign, hit }, i) => name !== drawn?.rows[i]?.name || sign !== drawn.rows[i]?.sign || hit !== drawn.rows[i]?.hit)) {
      list.replaceChildren(...rows.map((one, no) => {
        const row = document.createElement('div')
        row.id = `${id}-${no}`
        row.setAttribute('role', 'option')
        const code = document.createElement('code')
        code.textContent = visible(one.sign)
        row.append(named(one), ...(one.sign ? [code] : []))
        row.addEventListener('click', () => { take(view, no) })
        return row
      }))
    }
    drawn = next
    list.hidden = !rows.length
    foot.hidden = !next.foot
    foot.textContent = next.foot
    if (rows.length) foot.removeAttribute('role')
    else foot.setAttribute('role', 'status')
    ;[...list.children].forEach((row, no) => { row.setAttribute('aria-selected', String(no === at)) })
    list.children[at]?.scrollIntoView?.({ block: 'nearest' })
  }
  draw(now(view.state))
  return { dom: box, update: ({ state }) => { draw(now(state)) } }
}
