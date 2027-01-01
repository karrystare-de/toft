// The list of names in a SQL box (`offers.ts`): when it opens, and what each key does then. That comes
// before all: what is typed comes out as it was typed. Which names there are is in names.test.ts.
import type { EditorView } from '@codemirror/view'
import { describe, expect, it, vi } from 'vitest'
import type { Opening } from '../src/editor/editor'
import type { Known, ProfileTable } from '../src/editor/names'
import { editorNow, now, opened, pressIn, putIn, typeIn, useEditors } from './hands'

useEditors()
const LAKES: Known = {
  tables: [
    { lake: 'sales', name: 'customers', columns: [['customer_id', 'BIGINT'], ['name', 'VARCHAR'], ['region', 'VARCHAR']] },
    { lake: 'sales', name: 'orders', columns: [['order_id', 'BIGINT'], ['customer_id', 'BIGINT'], ['amount', 'DECIMAL(18,2)'], ['ordered_at', 'TIMESTAMP']] },
  ],
  binds: [], last: [],
}
function box(marked: string, { engine = 'duckdb', known = LAKES, ...more }: Partial<Opening> & { known?: Known } = {}): EditorView {
  const view = opened(marked, { language: 'sql', engine, ...more })
  editorNow()?.names(known)
  return view
}
const list = (view: EditorView) => view.dom.querySelector('.cm-names')
const rows = (view: EditorView) => [...view.dom.querySelectorAll('.cm-names [role=option]')]
const offered = (view: EditorView) => rows(view).map((row) => row.firstChild?.textContent)
const marked = (view: EditorView) => view.dom.querySelector('.cm-names [aria-selected=true]')?.firstChild?.textContent ?? null
const foot = (view: EditorView) => view.dom.querySelector('.cm-menu-foot')?.textContent

describe('what is typed comes out as it was typed', () => {
  const STATEMENTS: [engine: string, text: string][] = [
    ['duckdb', "select o.order_id, c.name\nfrom sales.orders o\njoin sales.customers c on c.customer_id = o.customer_id\nwhere o.amount > 100 and c.region = 'north'\norder by o.ordered_at desc\nlimit 10;"],
    ['duckdb', 'select id\nfrom orders\nwhere or\nnot in\nand as\n\nselect cust\nfrom sales.\norders o\nwhere o.\namount > 1'],
    ['duckdb', 'with recent as (select * from sales.orders where ordered_at >= now() - interval 7 day)\nselect region, sum(amount) as total from recent group by all order by total'],
    ['duckdb', 'select region, {id: order_id} as one, list[1:2]\nfrom sales.orders\nwhere region = $region and ordered_at >= cast($since as date)'],
    ['oracle', "SELECT NVL(shop_name, 'none') nam, TO_CHAR(day, 'YYYY-MM')\nFROM shops s\nWHERE s.day >= :since AND ROWNUM <= 10\nORDER BY nam"],
    ['oracle', 'select a, b from t\nwhere a = :a\nand b = :b\n/'],
    ['postgres', 'select "Order Date", count(*)\nfrom public.orders\nwhere day >= %(since)s and total::numeric > 5\ngroup by 1 -- by day, or\nfetch first 5 rows only'],
    ['sqlite', "select date(at, '-1 day') d, group_concat(name)\nfrom notes\nwhere day = :day\ngroup by d\nhaving count(*) > 1"],
  ]
  it.each(STATEMENTS)('on %s, letter by letter, with each line’s end: %s', async (engine, text) => {
    const view = box('¦', { engine, known: { ...LAKES, tables: engine === 'duckdb' ? LAKES.tables : [], binds: ['since', 'day', 'about'], last: [['ORDER_NO', 'NUMBER'], ['andy', 'text'], ['idle', 'text']] } })
    let opens = 0
    for (const letter of text) {
      await typeIn(view, letter)
      if (list(view)) opens += 1
      expect(marked(view)).toBeNull()
    }
    expect(view.state.doc.toString()).toBe(text)
    expect(opens).toBeGreaterThan(5) // it did open on the way
  }, 20_000)
})

describe('the list opens', () => {
  it('after two letters, with nothing marked, and is narrowed by the next', async () => {
    const view = box('select 1 from sales.orders where ¦')
    await typeIn(view, 'o')
    expect(list(view)).toBeNull()
    await typeIn(view, 'r')
    expect([offered(view).slice(0, 3), marked(view), foot(view)]).toEqual([['or', 'order_id', 'ordered_at'], null, '↓ to choose'])
    await typeIn(view, 'der_')
    expect(offered(view)).toEqual(['order_id'])
    await typeIn(view, 'x')
    expect(list(view)).toBeNull()
  })
  it('after a dot, and after a `:`', async () => {
    const view = box('select o¦ from sales.orders o')
    await typeIn(view, '.')
    expect([offered(view), marked(view)]).toEqual([['order_id', 'customer_id', 'amount', 'ordered_at'], null])
    editorNow()?.close()
    const other = box('select 1 from t where a = ¦', { engine: 'oracle', known: { ...LAKES, tables: [], binds: ['since'] } })
    await typeIn(other, ':')
    expect(offered(other)).toEqual([':since'])
  })
  it('with Ctrl+Space, its first name marked, at any place of the text', () => {
    const view = box('select ¦ from sales.orders')
    expect(pressIn(view, 'Ctrl+Space')).toBe(true)
    expect([offered(view)[0], marked(view), foot(view)]).toEqual(['order_id', 'order_id', expect.stringMatching(/^50 of \d+, type on\. Enter or Tab takes it, Esc closes$/)])
  })
  it('with Ctrl+Space over one that is open: its first is marked then', async () => {
    const view = box('¦')
    await typeIn(view, 'se')
    expect(marked(view)).toBeNull()
    pressIn(view, 'Ctrl+Space')
    expect(marked(view)).toBe('select')
  })
  it('and Ctrl+Space says it when there is nothing, until something is done', async () => {
    const view = box("select 'a¦'")
    expect(pressIn(view, 'Ctrl+Space')).toBe(true)
    expect([list(view)?.textContent, rows(view), list(view)?.querySelector('[role=status]')?.textContent]).toEqual(['Nothing to offer here', [], 'Nothing to offer here'])
    await typeIn(view, 'b')
    expect(list(view)).toBeNull()
    pressIn(view, 'Ctrl+Space')
    expect(pressIn(view, 'Escape')).toBe(true)
    expect(list(view)).toBeNull()
  })
  it('and what there is to say when there are no names yet, and offers them as they come', async () => {
    const view = box('select ¦ from sales.orders o', { known: { tables: [], binds: [], last: [], none: 'The names are not loaded. Alt+K loads them' } })
    await typeIn(view, 'o.')
    expect(list(view)).toBeNull() // nobody asked
    pressIn(view, 'Ctrl+Space')
    expect([foot(view), rows(view)]).toEqual(['The names are not loaded. Alt+K loads them', []])
    editorNow()?.names({ tables: [], binds: [], last: [], none: 'The names are being read' })
    expect(foot(view)).toBe('The names are being read')
    editorNow()?.names(LAKES)
    expect([offered(view), marked(view)]).toEqual([['order_id', 'customer_id', 'amount', 'ordered_at'], 'order_id'])
  })
  it('over a text that is too long to be read at each letter it doesn’t, and says so', async () => {
    const view = box(`${'-- a comment of a line\n'.repeat(5000)}¦`)
    await typeIn(view, 'sel')
    expect(list(view)).toBeNull()
    pressIn(view, 'Ctrl+Space')
    expect(list(view)?.textContent).toBe('The text is over 100,000 letters long: no names are offered')
  })
  it('has fifty names at most, and says of how many', () => {
    const columns = Array.from({ length: 120 }, (_, i): [string, string] => [`amount_${i}`, 'BIGINT'])
    const view = box('select t.amount¦ from sales.wide t', { known: { ...LAKES, tables: [{ lake: 'sales', name: 'wide', columns }] } })
    pressIn(view, 'Ctrl+Space')
    expect([rows(view).length, foot(view)]).toEqual([50, '50 of 120, type on. Enter or Tab takes it, Esc closes'])
    pressIn(view, 'ArrowUp') // the rows that show are the rows there are
    expect(marked(view)).toBe('amount_49')
    pressIn(view, 'ArrowDown')
    expect(marked(view)).toBe('amount_0')
    pressIn(view, 'ArrowUp')
    pressIn(view, 'Enter')
    expect(now(view)).toBe('select t.amount_49¦ from sales.wide t')
  })
  it('shows the letters that were typed in bold, with or without their marks', async () => {
    const view = box('select ¦ from sales.orders o join sales.customers c on true', { known: { ...LAKES, last: [['Tên khách', 'text']] } })
    const bold = () => rows(view).slice(0, 2).map((row) => [row.firstChild?.textContent, [...row.querySelectorAll('b')].map((one) => one.textContent)])
    await typeIn(view, 'cu')
    expect(bold()).toEqual([['o.customer_id', ['cu']], ['c.customer_id', ['cu']]])
    pressIn(view, 'Escape')
    await typeIn(view, ' ten')
    expect(bold()).toEqual([['Tên khách', ['Tên']]])
  })
  it('draws a row anew when its name has another type by now', () => {
    const view = box('select o.¦ from sales.orders o')
    pressIn(view, 'Ctrl+Space')
    const types = () => rows(view).map((row) => row.lastChild?.textContent)
    const was = types()
    editorNow()?.names({ ...LAKES, tables: LAKES.tables.map((table) => ({ ...table, columns: (table.columns ?? []).map(([name]) => [name, 'VARCHAR'] as const) })) })
    expect([was.length, new Set(was).has('VARCHAR'), types()]).toEqual([4, false, ['VARCHAR', 'VARCHAR', 'VARCHAR', 'VARCHAR']])
  })
  it('brings the marked row into sight', () => {
    const came: (string | null | undefined)[] = []
    const was = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollIntoView')
    Object.defineProperty(Element.prototype, 'scrollIntoView', { configurable: true, value(this: Element) { came.push(this.firstChild?.textContent) } })
    try {
      const view = box('select o.¦ from sales.orders o')
      pressIn(view, 'Ctrl+Space')
      pressIn(view, 'ArrowUp')
      expect(came).toEqual(['order_id', 'ordered_at'])
    } finally {
      if (was) Object.defineProperty(Element.prototype, 'scrollIntoView', was)
      else Reflect.deleteProperty(Element.prototype, 'scrollIntoView')
    }
  })
  it('shows what a name hides, and writes it as it is', () => {
    const view = box('select o.¦ from sales.odd o', { known: { ...LAKES, tables: [{ lake: 'sales', name: 'odd', columns: [['a\u202eb', 'BIGINT']] }] } })
    pressIn(view, 'Ctrl+Space')
    expect(offered(view)).toEqual(['a⟨202E⟩b'])
    pressIn(view, 'Enter')
    expect(now(view)).toBe('select o."a\u202eb"¦ from sales.odd o')
  })
  it('says what each name is', async () => {
    const view = box('select ¦ from sales.orders')
    await typeIn(view, 'cu')
    expect(rows(view).slice(0, 2).map((row) => [...row.childNodes].map(({ textContent }) => textContent))).toEqual([['customer_id', 'BIGINT'], ['current row', 'SQL word']])
  })
})

describe('a name that needs what stands before it written anew', () => {
  const known: Known = { tables: [{ number: 1, schema: 'Stock', own: false, name: 'parts', type: 'table', columns: null }], binds: [], last: [] }
  it('is taken with it, in one step that Ctrl+Z takes back', async () => {
    const view = box('select * from stock¦ p', { engine: 'postgres', known })
    await typeIn(view, '.')
    expect(offered(view)).toEqual(['"Stock".parts'])
    await typeIn(view, 'pa')
    expect([offered(view), rows(view)[0]?.querySelector('b')?.textContent]).toEqual([['"Stock".parts'], 'pa'])
    pressIn(view, 'ArrowDown')
    pressIn(view, 'Enter')
    expect(now(view)).toBe('select * from "Stock".parts¦ p')
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('select * from stock.pa¦ p')
  })
})

describe('the list doesn’t open', () => {
  it('in a text that is only read', () => {
    const view = box('se¦', { readOnly: true })
    expect(pressIn(view, 'Ctrl+Space')).toBe(false)
    expect(list(view)).toBeNull()
  })
  it('for what is pasted, put in, taken back or shown from elsewhere', async () => {
    const view = box('¦')
    view.dispatch({ changes: { from: 0, insert: 'sel' }, selection: { anchor: 3 }, userEvent: 'input.paste' })
    expect(list(view)).toBeNull()
    pressIn(view, 'Ctrl+Z')
    pressIn(view, 'Ctrl+Y')
    expect(list(view)).toBeNull()
    editorNow()?.show('sele')
    editorNow()?.put('sel')
    expect(list(view)).toBeNull()
  })
  it('as the cursor comes to a word, nor in the middle of one', async () => {
    const view = box('sel¦ect 1')
    pressIn(view, 'ArrowRight')
    expect(list(view)).toBeNull()
    await typeIn(view, 'x')
    expect(list(view)).toBeNull()
  })
  it('over picked letters', () => {
    const view = box('sel¦')
    view.dispatch({ selection: { anchor: 0, head: 3 } })
    pressIn(view, 'Ctrl+Space')
    expect([rows(view), list(view)?.textContent]).toEqual([[], 'Nothing to offer here'])
  })
  it('in a document', async () => {
    const view = opened('¦')
    await typeIn(view, 'select')
    expect(pressIn(view, 'Ctrl+Space')).toBe(false)
    expect(list(view)).toBeNull()
  })
})

describe('an input method', () => {
  /** A word that an input method makes: it is in the text while it is made. */
  async function compose(view: EditorView, words: string[], more: { at?: 'once' } = {}): Promise<void> {
    const { contentDOM } = view
    contentDOM.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
    for (const word of words) {
      const at = view.state.selection.main.head
      await putIn(view, word)
      expect(view.state.sliceDoc(at, at + word.length)).toBe(word)
      expect(list(view)).toBeNull()
    }
    contentDOM.dispatchEvent(Object.assign(new CompositionEvent('compositionend', { bubbles: true }), { data: words.join('') })) // the test’s page has no `data`
    if (!more.at) await moment()
  }
  const moment = () => new Promise((ok) => { setTimeout(ok, 80) })
  it('that makes a word has the list as the word is put in, with nothing marked, and none before', async () => {
    const view = box('¦')
    await compose(view, ['s', 'e', 'l'])
    expect([offered(view), marked(view), now(view)]).toEqual([['select'], null, 'sel¦'])
    expect([pressIn(view, 'Enter'), now(view)]).toEqual([true, 'sel\n¦'])
    pressIn(view, 'Backspace')
    if (now(view) !== 'sel¦') view.dispatch({ changes: { from: 3, to: 4 }, userEvent: 'delete.backward' })
    pressIn(view, 'Ctrl+Space')
    expect(marked(view)).toBe('select')
    await compose(view, ['e'])
    expect([now(view), marked(view)]).toEqual(['sele¦', null])
  })
  it('that makes none, or whose word the cursor has left by then, opens none', async () => {
    const view = box('se¦ cou')
    await compose(view, [])
    expect(list(view)).toBeNull()
    await compose(view, ['l'], { at: 'once' })
    pressIn(view, 'ArrowRight') // the key that put the word in goes on to do what it does
    view.dispatch({ selection: { anchor: 4 } })
    await moment()
    expect([list(view), now(view)]).toEqual([null, 'sel ¦cou'])
    view.dispatch({ selection: { anchor: 3 } })
    await compose(view, ['e'], { at: 'once' })
    view.dispatch({ selection: { anchor: 8 } }) // behind another word, which is there already
    await moment()
    expect([list(view), now(view)]).toEqual([null, 'sele cou¦'])
    view.dispatch({ changes: { from: 3, to: 4 } })
    view.dispatch({ selection: { anchor: 3 } })
    await typeIn(view, 'e')
    pressIn(view, 'Escape')
    await compose(view, ['c'])
    expect([list(view), now(view)]).toEqual([null, 'selec¦ cou']) // Esc holds for the word, however it is typed on
  })
  it('keeps its own keys: an Enter that ends a word takes no name', () => {
    const view = box('sel¦')
    pressIn(view, 'Ctrl+Space')
    view.contentDOM.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
    pressIn(view, 'Enter', { keyCode: 229, isComposing: true } as KeyboardEventInit)
    expect(now(view)).not.toContain('select')
  })
  it('that takes letters back and types them again, as UniKey does, changes nothing in what comes out', async () => {
    const view = box('select ¦ from sales.customers')
    await typeIn(view, 'na')
    expect(offered(view)[0]).toBe('name')
    pressIn(view, 'Backspace')
    if (now(view).includes('na¦')) view.dispatch({ changes: { from: 8, to: 9 }, userEvent: 'delete.backward' })
    await putIn(view, 'â')
    expect([now(view), offered(view)[0], marked(view)]).toEqual(['select nâ¦ from sales.customers', 'name', null])
  })
})

describe('its keys', () => {
  it('the arrows mark, round and round', async () => {
    const view = box('select o¦ from sales.orders o')
    await typeIn(view, '.')
    const marks = ['ArrowDown', 'ArrowDown', 'ArrowUp', 'ArrowUp', 'ArrowDown'].map((key) => [pressIn(view, key), marked(view)])
    expect(marks).toEqual([[true, 'order_id'], [true, 'customer_id'], [true, 'order_id'], [true, 'ordered_at'], [true, 'order_id']])
    expect(now(view)).toBe('select o.¦ from sales.orders o')
  })
  it.each(['Enter', 'Tab'])('%s takes the one that is marked, one step to take back', async (key) => {
    const view = box('select o.¦ from sales.orders o')
    await typeIn(view, 'cu')
    pressIn(view, 'ArrowDown')
    expect(pressIn(view, key)).toBe(true)
    expect([now(view), list(view)]).toEqual(['select o.customer_id¦ from sales.orders o', null])
    pressIn(view, 'Ctrl+Z')
    expect([now(view), list(view)]).toEqual(['select o.cu¦ from sales.orders o', null])
  })
  it('Enter is a line end and Tab leaves the box when none is marked', async () => {
    const view = box('¦')
    await typeIn(view, 'sel')
    expect([offered(view), pressIn(view, 'Tab'), now(view)]).toEqual([['select'], false, 'sel¦'])
    expect([pressIn(view, 'Enter'), now(view), list(view)]).toEqual([true, 'sel\n¦', null])
  })
  it('Shift+Tab leaves the box, and Shift+Enter is a line end, also when one is marked', () => {
    const view = box('sel¦')
    pressIn(view, 'Ctrl+Space')
    expect(pressIn(view, 'Shift+Tab')).toBe(false)
    expect([pressIn(view, 'Shift+Enter'), now(view)]).toEqual([true, 'sel\n¦'])
  })
  it('an Enter that is held down takes a name, and writes no lines after it', () => {
    const view = box('sel¦')
    pressIn(view, 'Ctrl+Space')
    pressIn(view, 'Enter')
    for (let i = 0; i < 3; i += 1) pressIn(view, 'Enter', { repeat: true })
    expect(now(view)).toBe('select¦')
    view.contentDOM.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', bubbles: true }))
    pressIn(view, 'Enter') // the next one is a line end, however soon it is
    pressIn(view, 'Enter', { repeat: true })
    expect(now(view)).toBe('select\n\n¦')
  })
  it('after a letter more, what an arrow marked is no longer marked; after Ctrl+Space the first one is', async () => {
    const view = box('select o.¦ from sales.orders o')
    await typeIn(view, 'or')
    pressIn(view, 'ArrowDown')
    await typeIn(view, 'd')
    expect([offered(view), marked(view)]).toEqual([['order_id', 'ordered_at'], null])
    pressIn(view, 'Ctrl+Space')
    pressIn(view, 'ArrowDown')
    await typeIn(view, 'er')
    expect(marked(view)).toBe('order_id')
    await typeIn(view, ' ')
    expect(list(view)).toBeNull()
    await typeIn(view, 'fr')
    expect([list(view) !== null, marked(view)]).toEqual([true, null]) // the next word was not asked for
  })
  it('Esc closes the list and nothing else, for the rest of that word', async () => {
    const view = box('select ¦')
    await typeIn(view, 'co')
    expect([pressIn(view, 'Escape'), list(view), now(view)]).toEqual([true, null, 'select co¦'])
    for (const letter of 'unt') {
      await typeIn(view, letter)
      expect(list(view)).toBeNull()
    }
    expect(pressIn(view, 'Escape')).toBe(false) // the form’s, or the page’s
    pressIn(view, 'Ctrl+Space')
    expect(offered(view)[0]).toBe('count')
    pressIn(view, 'Escape')
    await typeIn(view, ' fr')
    expect(offered(view)[0]).toBe('from')
  })
  it('a text that turns read-only closes it, and has its keys again', async () => {
    const view = box('select 1 ¦')
    await typeIn(view, 'fr')
    pressIn(view, 'ArrowDown')
    editorNow()?.fix(true)
    expect([list(view), pressIn(view, 'Tab'), now(view)]).toEqual([null, false, 'select 1 fr¦'])
  })
  it('and stays closed for the word over a Backspace and a step back', async () => {
    const view = box('select ¦')
    await typeIn(view, 'cou')
    pressIn(view, 'Escape')
    view.dispatch({ changes: { from: 9, to: 10 }, userEvent: 'delete.backward' })
    await typeIn(view, 'u')
    pressIn(view, 'Ctrl+Z')
    await typeIn(view, 'un')
    expect([now(view).endsWith('un¦'), list(view)]).toEqual([true, null])
  })
  it('a name that is taken is one step back, also with what is typed right behind it', async () => {
    const view = box('select ¦ from sales.orders')
    await typeIn(view, 'am')
    pressIn(view, 'ArrowDown')
    pressIn(view, 'Enter')
    await typeIn(view, ', x')
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('select amount¦ from sales.orders')
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('select am¦ from sales.orders')
  })
  it('a click beside its names closes it not, and the text keeps the focus', async () => {
    const view = box('¦')
    await typeIn(view, 'sel')
    const under = view.dom.querySelector('.cm-menu-foot')
    expect(under?.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }))).toBe(false)
    expect(offered(view)).toEqual(['select'])
  })
  it('Backspace makes it wider again, and closes it at a letter or none', async () => {
    const view = box('select 1 ¦')
    await typeIn(view, 'fro')
    expect(offered(view)).toEqual(['from'])
    const back = () => { view.dispatch({ changes: { from: view.state.selection.main.head - 1, to: view.state.selection.main.head }, userEvent: 'delete.backward' }) }
    back()
    expect(offered(view).length).toBeGreaterThan(0)
    back()
    expect(list(view)).toBeNull()
  })
  it('the cursor going elsewhere, a run, and the focus leaving close it', async () => {
    const view = box('select 1 ¦')
    for (const leave of [
      () => { pressIn(view, 'ArrowLeft') }, () => { const editor = editorNow(); editor?.sends(editor.part()) }, () => { view.contentDOM.dispatchEvent(new FocusEvent('blur')) },
    ]) {
      view.dispatch({ selection: { anchor: view.state.doc.length } })
      pressIn(view, 'Ctrl+Space')
      expect(list(view)).not.toBeNull()
      leave()
      expect(list(view)).toBeNull()
    }
  })
  it('a click takes a name too, and the text keeps the focus', async () => {
    const view = box('select o¦ from sales.orders o')
    await typeIn(view, '.')
    const row = rows(view)[2] as HTMLElement
    const press = new MouseEvent('mousedown', { bubbles: true, cancelable: true })
    row.dispatchEvent(press)
    row.click()
    expect([press.defaultPrevented, now(view)]).toEqual([true, 'select o.amount¦ from sales.orders o'])
  })
  it('a name takes the place of the whole word that the cursor is in', () => {
    const view = box('select cust¦om from sales.orders')
    pressIn(view, 'Ctrl+Space')
    pressIn(view, 'Enter')
    expect(now(view)).toBe('select customer_id¦ from sales.orders')
  })
})

describe('names that come while it is open', () => {
  it('are in it, and what is marked stays so', async () => {
    const view = box('select * from sa¦', { known: { ...LAKES, tables: [] } })
    editorNow()?.names(LAKES)
    expect(list(view)).toBeNull() // they open none
    pressIn(view, 'Ctrl+Space')
    pressIn(view, 'ArrowDown')
    expect(marked(view)).toBe('sales.orders')
    editorNow()?.names({ ...LAKES, tables: [{ lake: 'sales', name: 'accounts', columns: [] }, ...LAKES.tables] })
    expect([offered(view), marked(view)]).toEqual([['sales.accounts', 'sales.customers', 'sales.orders'], 'sales.orders'])
    editorNow()?.names({ ...LAKES, tables: [] })
    expect(list(view)).toBeNull()
  })
  it('another engine’s words come with the engine', async () => {
    const view = box('select ¦', { engine: 'oracle', known: { ...LAKES, tables: [] } })
    await typeIn(view, 'nv')
    expect(offered(view)).toEqual(['nvl', 'nvl2'])
    editorNow()?.written('sqlite')
    expect(list(view)).toBeNull()
    await typeIn(view, 'l')
    expect(list(view)).toBeNull()
  })
})

describe('at the dot of a table whose columns nobody has read', () => {
  const LINES: ProfileTable = { number: 7, schema: null, own: true, name: 'LINES', type: 'table', columns: null }
  const ORDERS: ProfileTable = { ...LINES, number: 8, name: 'ORDERS' }
  const none: Known = { tables: [LINES, ORDERS], binds: [], last: [], unread: ({ name }) => `Reading the columns of ${name}…` }
  const read: Known = { ...none, tables: [{ ...LINES, columns: [['LINE_ID', 'NUMBER'], ['AMOUNT', 'NUMBER']] }, ORDERS] }
  function waiting(text: string) {
    const wants = vi.fn()
    return { wants, view: box(text, { engine: 'oracle', known: none, wants }) }
  }
  it('the page is asked for them once, and the list says so and has them as they come', async () => {
    const { view, wants } = waiting('select l¦ from lines l')
    await typeIn(view, '.')
    expect([wants.mock.calls, foot(view), offered(view)]).toEqual([[[LINES, false]], 'Reading the columns of LINES…', []])
    expect(list(view)?.querySelector('[role=status]')?.textContent).toBe('Reading the columns of LINES…')
    await typeIn(view, 'li')
    expect([wants.mock.calls.length, foot(view)]).toEqual([1, 'Reading the columns of LINES…'])
    editorNow()?.names(read)
    expect([offered(view), marked(view), now(view)]).toEqual([['LINE_ID'], null, 'select l.li¦ from lines l'])
    expect(wants).toHaveBeenCalledOnce()
  })
  it('Ctrl+Space asks again each time, and marks the first as they come', () => {
    const { view, wants } = waiting('select l.¦ from lines l')
    expect(wants).not.toHaveBeenCalled() // a cursor that stands there asks for nothing
    pressIn(view, 'Ctrl+Space')
    pressIn(view, 'Ctrl+Space')
    expect(wants.mock.calls).toEqual([[LINES, true], [LINES, true]])
    editorNow()?.names(read)
    expect([offered(view), marked(view)]).toEqual([['LINE_ID', 'AMOUNT'], 'LINE_ID'])
  })
  it('what the page says of them is said anew, and another table is another question', async () => {
    const { view, wants } = waiting('select l¦ from lines l, orders o')
    await typeIn(view, '.')
    editorNow()?.names({ ...none, unread: () => 'They can’t be read' })
    expect(foot(view)).toBe('They can’t be read')
    await typeIn(view, 'x, o.')
    expect(wants.mock.calls).toEqual([[LINES, false], [ORDERS, false]])
  })
  it('its keys are those of the text, and Esc closes it: what comes then opens nothing', async () => {
    const { view } = waiting('select l¦ from lines l')
    await typeIn(view, '.')
    expect(pressIn(view, 'Tab')).toBe(false)
    expect(pressIn(view, 'Escape')).toBe(true)
    editorNow()?.names(read)
    expect(list(view)).toBeNull()
  })
  it('one that fits nothing that was typed meanwhile closes it', async () => {
    const { view } = waiting('select l¦ from lines l')
    await typeIn(view, '.xyz')
    editorNow()?.names(read)
    expect(list(view)).toBeNull()
  })
  it('the page may ask for it itself, once it was told that it may', () => {
    const { view, wants } = waiting('select l.¦ from lines l')
    editorNow()?.offer()
    expect([foot(view), wants.mock.calls]).toEqual(['Reading the columns of LINES…', [[LINES, true]]])
  })
})

it('a screen reader hears which list it is, and which name is marked', async () => {
  const view = box('select o¦ from sales.orders o')
  const said = (name: string) => view.contentDOM.getAttribute(name)
  expect(said('aria-description')).toBe('Ctrl+Space offers names. Tab takes the marked one, else it leaves the text')
  await typeIn(view, '.')
  expect([said('aria-haspopup'), said('aria-controls'), said('aria-activedescendant')]).toEqual(['listbox', 'cm-names', null])
  pressIn(view, 'ArrowDown')
  expect([list(view)?.querySelector('[role=listbox]')?.getAttribute('aria-label'), view.dom.querySelector(`#${said('aria-activedescendant')}`)?.firstChild?.textContent]).toEqual(['Names', 'order_id'])
  pressIn(view, 'Escape')
  expect(said('aria-controls')).toBeNull()
  editorNow()?.fix(true)
  expect(said('aria-description')).toBe('Tab leaves the text')
})
it('says nothing of a name to the page but what is typed: no listener is told while it is only offered', async () => {
  const typed = vi.fn()
  const view = box('sel¦', { typed })
  pressIn(view, 'Ctrl+Space')
  pressIn(view, 'ArrowDown')
  expect(typed).not.toHaveBeenCalled()
  pressIn(view, 'Enter')
  expect(typed).toHaveBeenCalledOnce()
})
