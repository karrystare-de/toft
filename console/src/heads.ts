// What stays under the header while a list scrolls: the row that has the page's filter, and under it the head
// of the table. `style.css` places them by three heights, and none is written there by hand: `--over`, what
// stays over the page itself; `--filters`, that of the row, which goes on in a second line where it has no
// room; and `--thead`, that of the table's own head, for a row that is walked to (`rows.ts`).
//
// Most tables stand in a box that scrolls sideways (`.scroll`), and a head goes with the nearest box that
// scrolls at all. A browser that lets a box scroll one way, and only cut off the other, has the head go
// sideways with its table and stay for the page. Edge and Chrome do; in one that does not, the head goes up
// with its rows. To move it by a script instead was tried with 5,000 rows: the page scrolled at 90 ms a
// frame, where it takes 6 ms without.
import { nextTick, onBeforeUnmount, watch } from 'vue'
import { filterIn } from './keys'

/** Whether a head stays for the page in a box that scrolls sideways. It is tried, once: a browser that says
 * it knows the words may still not do it, and would push each head down into its rows. */
function canStay(): boolean {
  const part = (css: string, inside: HTMLElement): HTMLElement => {
    const box = document.createElement('div')
    box.style.cssText = css
    inside.append(box)
    return box
  }
  const page = part('position:absolute;visibility:hidden;width:20px;height:20px;overflow:auto', document.body)
  const sideways = part('height:100px;overflow-x:auto;overflow-y:clip', page)
  const head = part('position:sticky;top:0;height:5px;width:40px', sideways)
  page.scrollTop = 30
  sideways.scrollLeft = 10
  const [its, at] = [head.getBoundingClientRect(), page.getBoundingClientRect()]
  page.remove()
  return !!at.height && Math.round(its.top - at.top) === 0 && Math.round(its.left - at.left) === -10
}
export const markHeads = (): void => { document.documentElement.toggleAttribute('data-heads', canStay()) }

/** The head of the table that `row` is in is as high as it is now, for `row` to stop under it. */
export function underHead(row: Element): void {
  const table = row.closest('table')
  if (table?.tHead) table.style.setProperty('--thead', `${table.tHead.offsetHeight}px`)
}

/** The row with the filter of the page in `pane` stays, and what is picked in it leads to where the list
 * begins: that is over the edge when its reader had scrolled down. */
export function useHeads(pane: () => HTMLElement | null | undefined): void {
  let row: HTMLElement | null = null
  const sized = new ResizeObserver(() => { row?.parentElement?.style.setProperty('--filters', `${Math.floor(row.getBoundingClientRect().height)}px`) })
  async function toStart({ type, target }: Event): Promise<void> {
    if (type === 'click' && !(target instanceof Element && target.closest('button'))) return
    await nextTick()
    const list = row?.nextElementSibling
    if (!row || !list) return
    const by = list.getBoundingClientRect().top - row.getBoundingClientRect().bottom
    if (by >= 0) return
    const box = pane()
    const scroller = box && /auto|scroll/.test(getComputedStyle(box).overflowY) ? box : document.scrollingElement
    scroller?.scrollBy({ top: by })
  }
  const picked = (event: Event) => void toStart(event)
  let boxes: Element[] = [] // the row, and the filters beside the list, which stay as it does
  function hear(how: 'addEventListener' | 'removeEventListener'): void {
    for (const box of boxes) for (const kind of ['input', 'change', 'click']) box[how](kind, picked)
  }
  function letGo(): void {
    sized.disconnect()
    hear('removeEventListener')
    boxes = []
    row = null
  }
  watch(() => filterIn(pane()), (field) => {
    letGo()
    row = field?.closest<HTMLElement>('.row:not(:has(h1))') ?? null // a page's own head goes up with it
    if (!row) return
    row.dataset.filters = ''
    sized.observe(row)
    boxes = [row, ...row.closest('.with-aside')?.querySelectorAll(':scope > aside[aria-label=Filters]') ?? []]
    hear('addEventListener')
  }, { flush: 'post', immediate: true })
  onBeforeUnmount(letGo)
}
