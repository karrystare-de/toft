// The grid of rows (`DataGrid`), by itself: what it reads of the rows it is given, which cells are picked,
// what is copied, sorted and found. What sorting, finding and the clipboard's text do with each value is in
// gridsort, gridfind and gridcopy.test.ts.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, shallowRef, type App } from 'vue'
import DataGrid, { type GridCell, type GridColumn } from '../src/components/DataGrid.vue'
import { ROW } from '../src/grid'
import { CELLS_MAX } from '../src/gridcopy'
import { keysNow } from '../src/keys'
import { hide, notice } from '../src/notices'

type Row = GridCell[]
const box = document.createElement('div')
let app: App | undefined
/** What the page put on the clipboard: nobody's own is touched. */
const copied: { text: string; html: string }[] = []
let refuse = false
beforeEach(() => {
  vi.useFakeTimers()
  copied.length = 0
  refuse = false
  const write = async ([item]: ClipboardItem[]) => {
    if (refuse) throw new Error('denied')
    const of = async (type: string) => (await item?.getType(type))?.text() ?? ''
    copied.push({ text: await of('text/plain'), html: await of('text/html') })
  }
  vi.stubGlobal('navigator', { ...navigator, clipboard: { write, writeText: () => Promise.reject(new Error('a table is on the clipboard with its text')) } })
})
afterEach(() => { app?.unmount(); app = undefined; box.remove(); hide(); vi.useRealTimers() })

const COLUMNS: GridColumn[] = [{ name: 'ID', type: 'int64', kind: 'number' }, { name: 'Name', type: 'string', kind: 'text' }, { name: 'at', type: 'timestamp[us]', kind: 'time' }]
const ROWS: Row[] = [['3', 'Müller', '2026-12-03 00:00:00'], ['1', 'Đặng', '2026-12-01 00:00:00'], ['2', null, '2026-12-02 00:00:00'], ['10', 'muller 2', null]]
interface Given { rows?: Row[]; columns?: GridColumn[]; before?: number; more?: boolean; tools?: boolean; whole?: (cells: readonly (readonly [number, number])[]) => Promise<string[]> }
async function show({ rows = ROWS, columns = COLUMNS, ...more }: Given = {}) {
  const given = shallowRef({ level: 'acme', label: 'Rows', columns, rows, tools: true, ...more })
  app = createApp({ setup: () => () => h(DataGrid, given.value) })
  document.body.append(box)
  app.mount(box)
  await vi.advanceTimersByTimeAsync(10) // Vue passes over an event of the moment its listener was made in
  const all = (what: string) => [...box.querySelectorAll<HTMLElement>(what)]
  const grid = all('[role=grid]')[0] as HTMLElement
  grid.focus()
  const says = () => box.textContent?.replace(/\s+/g, ' ') ?? ''
  const settle = async () => { for (let i = 0; i < 12; i += 1) { await vi.advanceTimersByTimeAsync(0); await nextTick() } }
  /** `Ctrl+Shift+End` where the focus is; whether the grid took it. */
  const press = async (...all: string[]): Promise<boolean> => {
    let taken = false
    for (const keys of all) {
      const held = keys.split('+')
      const key = held.pop() ?? ''
      const event = new KeyboardEvent('keydown', { key: key === 'Space' ? ' ' : key.length === 1 ? key.toLowerCase() : key, ctrlKey: held.includes('Ctrl'), shiftKey: held.includes('Shift'), altKey: held.includes('Alt'), bubbles: true, cancelable: true })
      document.activeElement?.dispatchEvent(event)
      taken = event.defaultPrevented
      await settle()
    }
    return taken
  }
  const click = async (one: HTMLElement | undefined, shift = false) => {
    for (const type of ['mousedown', 'click']) one?.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, shiftKey: shift }))
    await settle()
  }
  const cells = (what = '') => all('.grid-row').map((row) => [...row.querySelectorAll(`.grid-cell${what}`)].map((cell) => cell.textContent?.trim()))
  return {
    grid, all, says, press, click, settle, cells,
    set: async (more: Given) => { given.value = { ...given.value, ...more }; await settle() },
    /** The texts of the cells that are picked, row by row. */
    picked: () => cells('[aria-selected=true]').filter((row) => row.length),
    at: () => document.getElementById(grid.getAttribute('aria-activedescendant') ?? '')?.textContent?.trim(),
    ids: () => all('.grid-row').map((row) => row.querySelector('.grid-cell')?.textContent?.trim()),
    cell: (row: number, column: number) => all('.grid-row')[row]?.querySelectorAll<HTMLElement>('.grid-cell')[column],
    head: (column: number) => all('.grid-head .grid-cell')[column],
    button: (name: string) => all('button').find((one) => one.textContent?.trim().startsWith(name)),
    find: async (text: string) => {
      const field = all('.grid-find input')[0] as HTMLInputElement
      field.value = text
      field.dispatchEvent(new Event('input', { bubbles: true }))
      await settle()
    },
  }
}

it('a batch of 5,000 rows is not read whole: a screenful, and at first some to measure by', async () => {
  let read = 0
  const row = (): Row => new Proxy<Row>(['1'], { get: (cells, at, self) => { if (at === '0') read += 1; return Reflect.get(cells, at, self) as unknown } })
  const many = (count: number) => Array.from({ length: count }, row)
  const rows = many(4000)
  const page = await show({ rows, columns: COLUMNS.slice(0, 1) })
  expect(page.all('.grid-row').length).toBeGreaterThan(10)
  expect(read).toBeLessThan(400)
  read = 0
  await page.set({ rows: [...rows, ...many(1000)] })
  expect(read).toBeLessThan(200)
})

// -- picking ------------------------------------------------------------------------------------

it('Shift with the arrows picks from the cell with the focus, either way, and an arrow alone picks one', async () => {
  const page = await show()
  expect(page.picked()).toEqual([['3']])
  await page.press('ArrowRight', 'ArrowDown', 'Shift+ArrowRight', 'Shift+ArrowDown')
  expect(page.picked()).toEqual([['Đặng', '2026-12-01 00:00:00'], ['null', '2026-12-02 00:00:00']])
  expect(page.says()).toContain('Picked: 4 cells, 2 rows and 2 columns.')
  await page.press('Shift+ArrowUp', 'Shift+ArrowUp', 'Shift+ArrowLeft', 'Shift+ArrowLeft')
  expect(page.picked()).toEqual([['3', 'Müller'], ['1', 'Đặng']])
  await page.press('ArrowRight')
  expect(page.picked()).toEqual([['Müller']])
})
it('Shift with Home, End and PgDn, and with Ctrl, picks as far as they go', async () => {
  const page = await show()
  await page.press('ArrowDown', 'Shift+End')
  expect(page.picked()).toEqual([['1', 'Đặng', '2026-12-01 00:00:00']])
  await page.press('Shift+PageDown')
  expect(page.picked()).toHaveLength(3)
  await page.press('Ctrl+Shift+Home')
  expect(page.picked()).toEqual([['3'], ['1']])
  await page.press('ArrowRight', 'Ctrl+Shift+ArrowDown')
  expect(page.picked()).toEqual([['Müller'], ['Đặng'], ['null'], ['muller 2']])
})
it('a click picks a cell, one with Shift all from there, and no text of the page', async () => {
  const page = await show()
  await page.click(page.cell(1, 1))
  await page.click(page.cell(3, 0), true)
  expect(page.picked()).toEqual([['1', 'Đặng'], ['2', 'null'], ['10', 'muller 2']])
  const event = new MouseEvent('mousedown', { bubbles: true, cancelable: true, shiftKey: true })
  page.cell(0, 0)?.dispatchEvent(event)
  expect(event.defaultPrevented).toBe(true) // or the browser would mark the words between them, and Ctrl+C take those
})
it('Ctrl+A picks all that came, once, and Esc one cell again', async () => {
  const page = await show()
  await page.press('ArrowDown')
  expect(await page.press('Ctrl+A')).toBe(true)
  expect(page.says()).toContain('Picked: all 12 cells, 4 rows and 3 columns.')
  await page.set({ rows: [...ROWS, ['5', 'e', null]] })
  expect(page.says()).toContain('Picked: 12 cells, 4 rows and 3 columns.') // the fifth was not there
  expect(await page.press('Escape')).toBe(true)
  expect(page.picked()).toEqual([['1']])
  expect(await page.press('Escape')).toBe(false) // what else hears Esc has it now
})
it('whole rows and columns are picked by a key, and by their number and name', async () => {
  const page = await show()
  await page.press('ArrowDown', 'Shift+Space')
  expect(page.picked()).toEqual([['1', 'Đặng', '2026-12-01 00:00:00']])
  await page.press('Shift+ArrowDown')
  expect(page.says()).toContain('Picked: 6 cells, 2 rows and 3 columns.')
  await page.press('Escape', 'Ctrl+Space')
  expect(page.picked()).toEqual([['3'], ['1'], ['2'], ['10']])
  await page.press('Shift+ArrowRight')
  expect(page.says()).toContain('Picked: 8 cells, 4 rows and 2 columns.')
  const numbers = page.all('.grid-number')
  await page.click(numbers[2])
  expect(page.picked()).toEqual([['1', 'Đặng', '2026-12-01 00:00:00']])
  await page.click(numbers[4], true)
  expect(page.picked()).toHaveLength(3)
  await page.click(page.head(1), true)
  expect(page.picked()).toEqual([['Müller'], ['Đặng'], ['null'], ['muller 2']])
  await page.click(page.head(2), true)
  expect(page.says()).toContain('Picked: 8 cells, 4 rows and 2 columns.')
  await page.click(numbers[0])
  expect(page.says()).toContain('Picked: all 12 cells')
})
it('rows stay picked as more come and the first ones go; what is picked of those goes with them', async () => {
  const page = await show()
  await page.press('ArrowDown', 'Shift+ArrowDown', 'Shift+ArrowDown')
  expect(page.picked()).toEqual([['1'], ['2'], ['10']])
  await page.set({ rows: [...ROWS.slice(2), ['11', 'k', null], ['12', 'l', null]], before: 2 })
  expect(page.picked()).toEqual([['2'], ['10']])
  expect(page.at()).toBe('10')
  await page.set({ rows: [['12', 'l', null], ['13', 'm', null]], before: 5 })
  expect(page.picked()).toEqual([['12']])
})
it('a pick goes on from the row where it began, also once that one is elsewhere', async () => {
  const page = await show()
  await page.press('ArrowDown', 'ArrowDown', 'Shift+ArrowDown')
  await page.set({ rows: [...ROWS.slice(1), ['11', 'k', null]], before: 1 })
  await page.press('Shift+ArrowDown')
  expect(page.picked()).toEqual([['2'], ['10'], ['11']])
  // one that began at a column's name began at the first row, and that one is the third here
  await page.set({ rows: ROWS, before: 0 })
  await page.press('Escape', 'Ctrl+Home', 'ArrowUp', 'Shift+ArrowDown', 'Shift+ArrowDown')
  expect(page.picked()).toEqual([['3'], ['1']])
  await page.click(page.head(0))
  await page.press('Shift+ArrowDown')
  expect(page.picked()).toEqual([['2'], ['3']])
})
it('after Ctrl+A an arrow picks one cell, and Shift with an arrow two', async () => {
  const page = await show()
  await page.press('Ctrl+A', 'ArrowDown', 'Shift+ArrowDown')
  expect(page.picked()).toEqual([['1'], ['2']])
})
it('other columns begin anew', async () => {
  const page = await show()
  await page.click(page.head(1))
  await page.press('Ctrl+A')
  await page.set({ columns: COLUMNS.map((column) => ({ ...column })) })
  expect(page.says()).toContain('Picked: all 12 cells') // the same ones, in a new list
  await page.set({ columns: COLUMNS.slice(0, 1), rows: [['7'], ['6']] })
  expect(page.picked()).toEqual([['7']])
  expect(page.says()).not.toContain('Sorted by')
})

// -- copying ------------------------------------------------------------------------------------

it('Ctrl+C copies what is picked, as a table and as text with tabs, a null as an empty cell', async () => {
  const page = await show()
  await page.press('ArrowDown', 'Shift+ArrowDown', 'Shift+ArrowRight')
  expect(await page.press('Ctrl+C')).toBe(true)
  expect(copied.map(({ text }) => text)).toEqual(['1\tĐặng\r\n2\t'])
  expect(copied[0]?.html).toContain('<tr><td>2</td><td></td></tr>')
  expect(notice.value).toMatchObject({ text: 'Copied 4 cells, as Excel reads them.', hint: null })
})
it('a button copies it under the names of its columns, and the rows have the focus again', async () => {
  const page = await show()
  await page.press('Shift+ArrowRight')
  const button = page.button('Copy with names')
  button?.focus()
  await page.click(button)
  expect(copied[0]?.text).toBe('ID\tName\r\n3\tMüller')
  expect(notice.value?.text).toBe('Copied 2 cells with the names of 2 columns, as Excel reads them.')
  expect(document.activeElement).toBe(page.grid)
  await page.press('ArrowDown')
  await page.click(page.button('Copy'))
  expect(copied[1]?.text).toBe('Đặng') // the arrow went on from the cell that was reached
})
it('a cell that is cut is copied whole, all of them asked for at once', async () => {
  const cut = (text: string): GridCell => ({ cut: text.slice(0, 3), size: text.length })
  const whole = vi.fn(async (cells: readonly (readonly [number, number])[]) => cells.map(([row, column]) => `all of ${row}/${column}`))
  const page = await show({ rows: [['1', cut('abcdef'), null], ['2', 'short', null], ['3', cut('ghijkl'), null]], whole })
  await page.click(page.head(0)) // sorted, so that the places are not those of the page
  await page.click(page.head(0))
  await page.press('Ctrl+A', 'Ctrl+C')
  expect(whole.mock.calls).toEqual([[[[2, 1], [0, 1]]]])
  expect(copied[0]?.text).toBe('3\tall of 2/1\t\r\n2\tshort\t\r\n1\tall of 0/1\t')
  await page.press('ArrowRight', 'Enter')
  expect(page.says()).toContain('Name, row 1') // it shows whole too
})
it('a cut text that nobody has the rest of is copied as a part, and is never called whole', async () => {
  const cut = (text: string, size: number | null): GridCell => ({ cut: text, size })
  const page = await show({ tools: false, rows: [['1', cut('abc', 5000), null], ['2', 'short', null], ['3', cut('ghi', null), null]] })
  await page.press('ArrowRight', 'Ctrl+C')
  expect(copied[0]?.text).toBe('abc…')
  expect(notice.value).toMatchObject({ text: 'Copied the first 3 of 5,000 characters: this page has no more of it.', hint: null })
  await page.press('Ctrl+End', 'ArrowLeft', 'Ctrl+C')
  expect(notice.value?.text).toBe('Copied the first 3 characters: this page has no more of it.') // how many there are is not known
  await page.press('ArrowUp', 'Ctrl+C')
  expect(notice.value?.text).toBe('Copied the whole value.')
  await page.press('Shift+ArrowUp', 'Ctrl+C')
  expect(notice.value).toMatchObject({ text: 'Copied 2 cells, as Excel reads them.', hint: '1 of 2 cells is cut at 3 characters: this page has no more of it.' })
  await page.press('Ctrl+A', 'Ctrl+C')
  expect(copied.at(-1)?.text).toBe('1\tabc…\t\r\n2\tshort\t\r\n3\tghi…\t')
  expect(notice.value).toMatchObject({ text: 'Copied 9 cells, as Excel reads them.', hint: '2 of 9 cells are cut at 3 characters: this page has no more of them.' })
  const lines = () => keysNow().find(({ name }) => name === 'In the rows')?.lines.map(({ does }) => does).join(' ')
  expect(lines()).not.toContain('whole')
  await page.press('Escape', 'Ctrl+Home', 'ArrowRight', 'Enter')
  expect(page.all('pre')[0]?.textContent).toBe('abc…')
  expect(page.says()).toContain('Only the first 3 of 5,000 characters: this page has no more of it.')
  await page.click(page.button('Copy this part'))
  expect(copied.at(-1)?.text).toBe('abc…')
  expect(notice.value?.text).toBe('Copied the first 3 of 5,000 characters: this page has no more of it.')
  expect(page.says()).not.toContain('whole')
})
it('when one of them can’t be had nothing is copied, and it is said', async () => {
  const page = await show({ rows: [['1', { cut: 'a', size: 900 }, null]], whole: () => Promise.reject(new Error('gone')) })
  await page.press('Ctrl+A', 'Ctrl+C')
  expect(copied).toEqual([])
  expect(notice.value?.failed).toBe(true)
  expect(notice.value?.text).toMatch(/^nothing was copied: /)
})
it('of two copies the later one is on the clipboard, though the first was slower', async () => {
  let give: (texts: string[]) => void = () => undefined
  const page = await show({ rows: [['1', { cut: 'a', size: 900 }, null]], whole: () => new Promise((done) => { give = done }) })
  await page.press('Shift+ArrowRight', 'Ctrl+C', 'Home', 'Ctrl+C')
  expect(copied.map(({ text }) => text)).toEqual(['1'])
  give(['a, and all of it'])
  await page.settle()
  expect(copied.map(({ text }) => text)).toEqual(['1'])
  expect(notice.value?.text).toBe('Copied the whole value.')
})
it('more cells than one copy takes are refused, with how many it does, and so are too long texts', async () => {
  const rows = Array.from({ length: CELLS_MAX / 3 + 1 }, (): Row => ['1', 'a', null])
  const page = await show({ rows })
  await page.press('Ctrl+A', 'Ctrl+C')
  expect(copied).toEqual([])
  expect(notice.value).toMatchObject({ failed: true, text: '30,003 cells are more than one copy takes: 30,000 at most', hint: 'Pick fewer, or save all rows to a file.' })
  const whole = vi.fn(async () => ['a'])
  await page.set({ rows: [['1', { cut: 'a', size: 3_000_000 }, null], ['2', { cut: 'b', size: 2_000_000 }, null]], whole })
  await page.press('Ctrl+A', 'Ctrl+C')
  expect(notice.value?.text).toBe('5,000,002 characters are more than one copy takes: 5,000,000 at most')
  expect(whole).not.toHaveBeenCalled()
  await page.press('Escape', 'Ctrl+Home', 'ArrowRight', 'Ctrl+C')
  expect(copied).toHaveLength(1) // one value alone is copied, however long
})
it('a null alone has nothing to copy, and a browser that refuses says so', async () => {
  const page = await show()
  await page.press('ArrowRight', 'ArrowDown', 'ArrowDown', 'Ctrl+C')
  expect(notice.value?.text).toBe('A null has no text to copy.')
  refuse = true
  await page.press('ArrowUp', 'Ctrl+C')
  expect(notice.value).toMatchObject({ failed: true, text: 'the browser did not let the page copy the cells' })
  expect(copied).toEqual([])
})
it('the words that the mouse marked in a cell are the browser’s to copy, until a key picks cells', async () => {
  const page = await show()
  window.getSelection()?.selectAllChildren(page.cell(0, 1) as Node)
  expect(await page.press('Ctrl+C')).toBe(false)
  await page.press('ArrowDown')
  expect(await page.press('Ctrl+C')).toBe(true)
  expect(copied[0]?.text).toBe('1')
})

// -- sorting ------------------------------------------------------------------------------------

it('a press on a column’s name sorts the rows that came, says so, and the third one has them as they came', async () => {
  const page = await show({ more: true })
  await page.click(page.head(0))
  expect(page.ids()).toEqual(['1', '2', '3', '10'])
  expect(page.says()).toContain('Sorted by ID, smallest first: only the 4 rows that came, not the rest.')
  expect(page.head(0)?.getAttribute('aria-sort')).toBe('ascending')
  await page.click(page.head(0))
  expect(page.ids()).toEqual(['10', '3', '2', '1'])
  expect(page.says()).toContain('Sorted by ID, largest first')
  expect(page.head(0)?.getAttribute('aria-sort')).toBe('descending')
  await page.click(page.head(0))
  expect(page.ids()).toEqual(['3', '1', '2', '10'])
  expect(page.says()).not.toContain('Sorted by')
  expect(page.head(0)?.getAttribute('aria-sort')).toBeNull()
  await page.set({ more: false })
  await page.click(page.head(1))
  expect(page.says()).toMatch(/Sorted by Name, A to Z: only the 4 rows that came\.(?! There)/)
})
it('a sort begins at the top, and a reader of the page is told the rows in the order they show in', async () => {
  const page = await show({ rows: Array.from({ length: 300 }, (_, at): Row => [String(300 - at), 'a', null]), before: 500 })
  await page.press('Ctrl+End')
  expect(page.grid.scrollTop).toBeGreaterThan(0)
  await page.click(page.head(0))
  expect(page.grid.scrollTop).toBe(0)
  expect(page.ids()[0]).toBe('1')
  const places = page.all('.grid-row').slice(0, 3).map((row) => [row.getAttribute('aria-rowindex'), row.querySelector('.grid-number')?.textContent])
  expect(places).toEqual([['502', '800'], ['503', '799'], ['504', '798']])
  await page.press('Home', 'ArrowRight', 'Enter')
  expect(page.says()).toContain('Name, row 800') // the number it came with, of all that did
})
it('each row keeps the number it came with, and stays picked', async () => {
  const page = await show()
  await page.press('ArrowDown', 'Shift+ArrowDown')
  await page.click(page.head(0))
  expect(page.all('.grid-row .grid-number').map((one) => one.textContent)).toEqual(['2', '3', '1', '4'])
  expect(page.picked()).toEqual([['1'], ['2']])
  await page.click(page.head(0))
  expect(page.picked()).toEqual([['2'], ['1']])
  expect(page.at()).toBe('2')
  await page.press('ArrowDown') // and an arrow goes by what shows
  expect(page.at()).toBe('1')
  await page.press('Shift+ArrowUp', 'Shift+ArrowUp', 'Ctrl+C')
  expect(copied[0]?.text).toBe('3\r\n2\r\n1')
})
it('rows that come while they are sorted go where they belong, and the row with the focus stays in its place on the page', async () => {
  const some = (from: number, many: number): Row[] => Array.from({ length: many }, (_, at) => [String(from + at * 2), 'x', null])
  const page = await show({ rows: some(1, 100) })
  await page.click(page.head(0))
  await page.press(...Array.from({ length: 4 }, () => 'PageDown'))
  const [at, top] = [page.at(), page.grid.scrollTop]
  expect(at).toBe('121')
  expect(top).toBeGreaterThan(0)
  await page.set({ rows: [...some(1, 100), ...some(2, 100)] })
  expect(page.at()).toBe(at)
  expect(page.grid.scrollTop - top).toBe(60 * ROW)
  expect(page.ids()).toContain('120')
  await page.set({ rows: [...some(1, 100), ...some(2, 100)].slice(50), before: 50 }) // 1 to 99 went
  expect(page.at()).toBe(at)
  expect(page.ids()).not.toContain('99')
})
it('by the keys alone: up to the name, Enter, and back to the order they came in', async () => {
  const page = await show()
  await page.press('ArrowDown', 'Ctrl+ArrowUp', 'ArrowUp')
  expect(page.at()).toContain('ID')
  expect(page.says()).toContain('On the name of ID: Enter sorts by it.')
  await page.press('ArrowRight', 'Enter')
  expect(page.says()).toContain('Sorted by Name, A to Z')
  expect(page.at()).toContain('Name')
  await page.press('ArrowDown')
  expect(page.at()).toBe('Đặng')
  const back = page.button('Back to the order they came in')
  back?.focus()
  await page.click(back)
  expect(page.ids()).toEqual(['3', '1', '2', '10'])
  expect(document.activeElement).toBe(page.grid) // the button went
})

// -- finding ------------------------------------------------------------------------------------

it('Ctrl+F in the grid finds in the rows that came: how many, the next one and the one before', async () => {
  const page = await show({ more: true })
  expect(await page.press('Ctrl+F')).toBe(true)
  expect(document.activeElement?.getAttribute('aria-label')).toBe('Find in the rows that came')
  expect(page.says()).toContain('Looks in the 4 rows that came.')
  await page.find('MULLER')
  expect(page.says()).toContain('1 of 2, in the 4 rows that came.')
  expect(page.at()).toBe('Müller')
  expect(page.cells('.is-hit').flat()).toEqual(['Müller', 'muller 2'])
  await page.press('Enter')
  expect(page.at()).toBe('muller 2')
  expect(page.says()).toContain('2 of 2, in')
  await page.press('Enter')
  expect(page.at()).toBe('Müller') // round
  await page.press('Shift+Enter')
  expect(page.at()).toBe('muller 2')
  await page.find('nobody')
  expect(page.says()).toContain('Not in the 4 rows that came. There are more: read on, or ask for it in SQL.')
  await page.press('Escape')
  expect(document.activeElement).toBe(page.grid)
  expect(page.at()).toBe('muller 2')
  expect(page.all('.grid-find, .is-hit')).toEqual([])
})
it('it goes to the first one from where its reader is, and as letters are added not past one', async () => {
  const page = await show({ rows: [['1', 'abc', null], ['2', 'ab', null], ['3', 'abc', null]] })
  await page.press('ArrowDown', 'Ctrl+F')
  await page.find('a')
  expect(page.at()).toBe('ab')
  await page.find('abc')
  expect([page.at(), page.says()]).toEqual(['abc', expect.stringContaining('2 of 2')])
  await page.find('ab')
  expect(page.at()).toBe('ab')
  await page.press('Enter') // and it begins from where a step took its reader
  await page.find('a')
  expect([page.at(), page.says()]).toEqual(['abc', expect.stringContaining('3 of 3')])
})
it('of several words a cell that is marked holds each, in any order', async () => {
  const page = await show({ rows: [['1', 'red apple', null], ['2', 'apple', null], ['3', 'Apple, dark red', null], ['4', 'red', null]] })
  await page.press('Ctrl+F')
  await page.find('red apple')
  expect(page.cells('.is-hit').flat()).toEqual(['red apple', 'Apple, dark red'])
  expect(page.says()).toContain('1 of 2')
})
it('in rows that are the other way round the next one is the one further down', async () => {
  const page = await show({ rows: [['1', 'a one', null], ['2', 'b', null], ['3', 'a three', null], ['4', 'a four', null]] })
  await page.click(page.head(0))
  await page.click(page.head(0)) // largest first: 4, 3, 2, 1
  await page.press('Ctrl+Home', 'Ctrl+F')
  await page.find('a')
  const been = [page.at()]
  for (const keys of ['Enter', 'Enter', 'Shift+Enter']) { await page.press(keys); been.push(page.at()) }
  expect(been).toEqual(['a four', 'a three', 'a one', 'a three'])
})
it('in sorted rows it goes by what shows, and rows that come are looked through too', async () => {
  const page = await show()
  await page.click(page.head(0))
  await page.press('Ctrl+Home', 'Ctrl+F')
  await page.find('2026-12')
  await page.press('Enter')
  expect(page.at()).toBe('2026-12-02 00:00:00')
  expect(page.says()).toContain('2 of 3')
  await page.set({ rows: [...ROWS, ['0', 'x', '2026-12-09 00:00:00']] })
  expect(page.says()).toContain('3 of 4, in the 5 rows that came.')
})
it('@ and a column’s name goes to it, and on to the next that begins so', async () => {
  const named = (name: string): GridColumn => ({ name, type: 'string', kind: 'text' })
  const page = await show({ columns: ['id', 'Größe', 'gross', 'x'].map(named), rows: [['a', 'b', 'c', 'd'], ['e', 'f', 'g', 'h']] })
  await page.press('ArrowDown', 'Ctrl+F')
  await page.find('@')
  expect(page.says()).toContain('Type a column’s name.')
  await page.find('@gro')
  expect([page.at(), page.says()]).toEqual(['f', expect.stringContaining('Größe is column 2 of 4, 1 of 2 that begin so.')])
  await page.press('Enter')
  expect([page.at(), page.says()]).toEqual(['g', expect.stringContaining('gross is column 3 of 4, 2 of 2 that begin so.')])
  await page.find('@oss') // in the middle of one
  expect(page.says()).toContain('No column’s name begins with that.')
})
it('that a long text is found only as far as it shows is said while there is one', async () => {
  const page = await show({ rows: [['1', { cut: 'abc', size: 900 }, null]] })
  await page.press('Ctrl+F')
  expect(page.says()).toContain('Long texts are looked through only as far as they show.')
  await page.find('abc')
  expect(page.says()).toContain('1 of 1, in the one row that came. Long texts')
  await page.set({ rows: ROWS })
  expect(page.says()).not.toContain('Long texts')
})
it('Ctrl+C in the field copies the cell that was found, and what is picked of the field’s own text when there is any', async () => {
  const page = await show()
  await page.press('Ctrl+F')
  await page.find('Đặng')
  const field = document.activeElement as HTMLInputElement
  field.setSelectionRange(0, 2)
  expect([await page.press('Ctrl+C'), copied]).toEqual([false, []])
  field.setSelectionRange(2, 2)
  expect(await page.press('Ctrl+C')).toBe(true)
  expect(copied.map(({ text }) => text)).toEqual(['Đặng'])
  expect(document.activeElement).toBe(field)
})
it('outside the grid Ctrl+F is the browser’s, and in it with Shift or Alt too', async () => {
  const page = await show()
  expect(await page.press('Ctrl+Shift+F')).toBe(false)
  expect(await page.press('Ctrl+Alt+F')).toBe(false)
  page.button('Copy with names')?.focus()
  expect(await page.press('Ctrl+F')).toBe(false)
  expect(page.all('.grid-find')).toEqual([])
})
it('the sheet of keys says them where the focus is: among the rows, or in the field', async () => {
  const page = await show()
  const keys = () => keysNow().find(({ name }) => name === 'In the rows')?.lines.flatMap((line) => line.keys.split(' | ')) ?? []
  expect(keys()).toEqual(expect.arrayContaining(['Shift+ArrowDown', 'Ctrl+A', 'Ctrl+C', 'Ctrl+F', 'Ctrl+Space', 'Shift+Space', 'Enter']))
  await page.press('Ctrl+F')
  expect(keys()).toEqual(['Enter', 'Shift+Enter', 'Escape', 'Ctrl+C', 'Ctrl+F'])
})
it('a grid among others on its page has no buttons over it, and the keys all the same', async () => {
  const page = await show({ tools: false })
  expect(page.all('button')).toEqual([])
  await page.press('Ctrl+A', 'Ctrl+C')
  expect(copied[0]?.text.split('\r\n')).toHaveLength(4)
  expect(page.says()).toContain('Picked: all 12 cells')
  await page.click(page.head(0))
  expect(page.button('Back to the order')?.getAttribute('aria-keyshortcuts')).toBeNull()
})
