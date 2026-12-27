// The `/` menu of a text (`menu.ts`): when it opens, what it puts in, and that it writes nothing else.
// `¦` is the cursor.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import type { EditorView } from '@codemirror/view'
import { describe, expect, it, vi } from 'vitest'
import { editorNow, now, opened, pressIn, typeIn, useEditors } from './hands'

useEditors()
const rows = (view: EditorView) => [...view.dom.querySelectorAll('.cm-menu [role=option]')].map((row) => row.firstChild?.textContent)
const foot = (view: EditorView) => view.dom.querySelector('.cm-menu-foot:not([hidden])')?.textContent ?? null
/** Type it, where `↓` is that key. */
async function typed(view: EditorView, text: string): Promise<void> {
  for (const part of text.split(/(↓)/)) {
    if (part === '↓') pressIn(view, 'ArrowDown')
    else await typeIn(view, part)
  }
}
const marked = (view: EditorView) => view.dom.querySelector('.cm-menu [aria-selected=true]')?.firstChild?.textContent ?? null
/** What is offered once `letters` are typed at the cursor of `text`. */
async function offered(text: string, letters: string, more = {}): Promise<(string | null | undefined)[]> {
  const view = opened(text, more)
  await typeIn(view, letters)
  const found = rows(view)
  editorNow()?.close()
  return found
}

describe('it opens', () => {
  const ALL = ['Heading 1', 'Heading 2', 'Heading 3', 'Table', 'Checklist', 'Code', 'Diagram', 'Callout', 'Link']
  it.each([['at the start of a line', '¦'], ['after a space', 'some words ¦'], ['in a list', '- ¦'], ['in a quote', '> ¦'], ['before words', '¦ some']])('%s', async (_what, text) => {
    expect(await offered(text, '/')).toEqual(ALL)
  })
  it('with File too, where the page can ask for one', async () => {
    expect(await offered('¦', '/', { takes: () => undefined, asks: () => undefined })).toEqual([...ALL.slice(0, -1), 'File', 'Link'])
  })
  it('and is narrowed by what is typed, also by other words and more than one', async () => {
    const cases: [string, string[]][] = [
      ['/h', ['Heading 1', 'Heading 2', 'Heading 3']], ['/heading 2', ['Heading 2']], ['/H2', ['Heading 2']], ['/ta', ['Table', 'Checklist']], ['/todo', ['Checklist']],
      ['/sql', ['SQL']], ['/code', ['Code', 'SQL', 'Python']], ['/mermaid', ['Diagram']], ['/warn', ['Warning']], ['/zzz', []],
    ]
    for (const [typed, want] of cases) expect(await offered('¦', typed), typed).toEqual(want)
  })
  it.each([
    ['in a path', 'see ¦', '/etc/hosts'], ['nor after it', 'see ¦', '/etc/hosts and'], ['between words', '¦', 'and/or'], ['in a fraction', '¦', '1/2'], ['in a date', 'on ¦', '26/12/2026'], ['in an address', '¦', 'http://a.b/'],
    ['for two', '¦', '//'], ['for a / alone', 'a ¦', '/ b'], ['in a block of code', '```\n¦\n```', '/'], ['in a word of code', '`a ¦`', '/'], ['in words that go on', '¦', '/table for two'], ['with two blanks', '¦', '/table  '],
    ['in a word of code that has no end yet', 'run `cmd ¦', '/c'], ['with more signs, nor behind one that has', '`` a ` b ¦', '/c'],
  ])('not %s', async (_what, text, typed) => {
    expect(await offered(text, typed)).toEqual([])
  })
  it('but behind a word of code that has its end, and a sign that is a letter', async () => {
    for (const text of ['`a` ¦', '``a`b`` ¦', '\\` ¦']) expect((await offered(text, '/ta')).length, text).toBeGreaterThan(0)
  })
  it('for one that is typed, and not for one that is there, pasted, or in a read-only text', async () => {
    const view = opened('a /¦ b')
    view.dispatch({ selection: { anchor: 0 } })
    view.dispatch({ selection: { anchor: 3 } })
    view.dispatch({ changes: { from: 0, insert: '/' }, selection: { anchor: 1 }, userEvent: 'input.paste' })
    expect(rows(view)).toEqual([])
    editorNow()?.close()
    const fixed = opened('¦', { readOnly: true })
    pressIn(fixed, '/')
    expect(rows(fixed)).toEqual([])
  })
})

/** What the console's README says each choice writes: `⏎` is a line end there. */
const README = readFileSync(join(__dirname, '../../src/toft/console/README.md'), 'utf-8')
const TOLD = [...README.matchAll(/^ *\| (`\/.*?) \| (.*) \|$/gm)].flatMap(([, typed = '', writes = '']) => {
  const ways = [...writes.matchAll(/(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)/g)].map(([, , way = '']) => way.replaceAll('\\|', '|').replaceAll('⏎', '\n').replace(/^ (`.*`) $/s, '$1'))
  return [...typed.matchAll(/`(\/[\w ]+)`/g)].map(([, word = ''], at): [string, string | undefined] =>
    [word, /^.(callout|tip|important|warning|caution)$/.test(word) ? ways[0]?.replace('NOTE', at ? word.slice(1).toUpperCase() : 'NOTE') : ways[at]])
}).filter(([word]) => word !== '/file') // it asks for one: intext.test.ts

describe('Enter', () => {
  it('has a line in the README for each choice', async () => {
    expect(TOLD.map(([word]) => word.slice(1))).toEqual(['heading 1', 'heading 2', 'heading 3', 'table', 'checklist', 'code', 'sql', 'python', 'diagram', 'callout', 'tip', 'important', 'warning', 'caution', 'link'])
  })
  it.each(TOLD)('puts in what the README says of %s', async (typed, writes) => {
    const view = opened('¦')
    await typeIn(view, typed)
    pressIn(view, 'Enter')
    expect(now(view)).toBe(writes)
  })
  it.each([
    ['with a / alone is a line end', '¦', '/', '/\n¦'], ['with nothing that fits, too', '¦', '/etc', '/etc\n¦'], ['in a path in a list goes on with the list', '- ¦', '/etc', '- /etc\n- ¦'],
    ['puts in a heading', '¦', '/h2', '## ¦'], ['a table', '¦', '/table', '| ¦ |  |\n| --- | --- |\n|  |  |'], ['a checklist', '¦', '/check', '- [ ] ¦'], ['the box of a line of a list', '- ¦', '/check', '- [ ] ¦'],
    ['code', '¦', '/code', '```\n¦\n```'], ['code of a language', '¦', '/py', '```python\n¦\n```'], ['a diagram', '¦', '/diagram', '```mermaid\nflowchart LR\n  «A[One] --> B[Two]»\n```'],
    ['a callout', '¦', '/call', '> [!NOTE]\n> ¦'], ['another', '¦', '/caution', '> [!CAUTION]\n> ¦'], ['a link', 'see ¦ too', '/link↓', 'see [[¦ too'],
    ['a block under words, and leaves them as they are', 'one ¦\ntwo', '/h1↓', 'one \n\n# ¦\n\ntwo'], ['also before words', '¦ one', '/code', ' one\n\n```\n¦\n```'], ['a table apart from the words above and below', 'one\n¦\ntwo', '/table', 'one\n\n| ¦ |  |\n| --- | --- |\n|  |  |\n\ntwo'],
    ['in a quote what stays in it', '> ¦', '/code', '> ```\n> ¦\n> ```'], ['under the words of a quote', '> one ¦', '/check↓', '> one \n> \n> - [ ] ¦'],
    ['behind words is a line end, whatever they say', 'Run chkdsk ¦', '/f', 'Run chkdsk /f\n¦'], ['in a line of a list goes on with it', '- 120 km ¦', '/h', '- 120 km /h\n- ¦'], ['behind a heading’s sign', '# ¦', '/table', '# /table\n¦'],
    ['behind words chooses what ↓ marked', 'Run ¦', '/l↓', 'Run [[¦'], ['and not once more was typed', 'Score 1 ¦', '/↓2', 'Score 1 /2\n¦'], ['in a quote and a list chooses at their start', '> - ¦', '/check', '> - [ ] ¦'],
    ['and behind a box', '- [ ] ¦', '/link', '- [ ] [[¦'], ['and behind blanks', '  ¦', '/h1', '  # ¦'],
  ])('%s', async (_what, before, letters, after) => {
    const view = opened(before)
    await typed(view, `${letters}\n`)
    expect(now(view)).toBe(after)
    expect(rows(view)).toEqual([])
  })
  it.each(TOLD)('pressed again at once writes nothing after %s', async (letters, writes) => {
    for (const clicked of [false, true]) {
      const view = opened('¦')
      await typeIn(view, letters)
      if (clicked) view.dom.querySelector<HTMLElement>('.cm-menu [role=option]')?.click()
      else pressIn(view, 'Enter')
      for (const key of ['Enter', 'Shift+Enter', 'Enter']) expect(pressIn(view, key)).toBe(true)
      expect(now(view)).toBe(writes)
      vi.spyOn(performance, 'now').mockReturnValue(performance.now() + 501)
      pressIn(view, 'Enter')
      expect(now(view)).not.toBe(writes)
      vi.restoreAllMocks()
      vi.spyOn(document, 'hasFocus').mockReturnValue(true)
      editorNow()?.close()
    }
  })
  it('works at once after a letter', async () => {
    const view = opened('¦')
    await typeIn(view, '/check\na\n')
    expect(now(view)).toBe('- [ ] a\n- [ ] ¦')
  })
  it('is one step to take back, which leaves the letters that were typed', async () => {
    const view = opened('a\n\n¦')
    await typeIn(view, '/table\n')
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('a\n\n/table¦')
    expect(rows(view)).toEqual([])
  })
  it('chooses the one that ↑ and ↓ came to, round and round', async () => {
    const view = opened('¦')
    await typeIn(view, '/')
    const seen = [marked(view)]
    for (const key of ['ArrowDown', 'ArrowDown', 'ArrowUp', 'ArrowUp']) { pressIn(view, key); seen.push(marked(view)) }
    expect(seen).toEqual([null, 'Heading 1', 'Heading 2', 'Heading 1', 'Link'])
    expect(foot(view)).toBeNull()
    const said = () => ['aria-haspopup', 'aria-controls', 'aria-activedescendant'].map((name) => view.contentDOM.getAttribute(name))
    expect(said()).toEqual(['listbox', 'cm-menu', 'cm-menu-8'])
    expect(view.dom.querySelector('.cm-menu')?.classList.contains('cm-names')).toBe(false) // which are wider, and in the letters of SQL
    pressIn(view, 'Enter')
    expect([now(view), ...said()]).toEqual(['[[¦', null, null, null])
  })
})

it('says at its foot that ↓ chooses, as long as nothing is marked', async () => {
  const view = opened('¦')
  await typeIn(view, '/')
  expect([marked(view), foot(view)]).toEqual([null, '↓ to choose'])
  await typeIn(view, 'ta')
  expect([marked(view), foot(view)]).toEqual(['Table', null])
  editorNow()?.close()
  const behind = opened('Run ¦')
  await typeIn(behind, '/ta')
  expect([marked(behind), foot(behind), behind.dom.querySelector('.cm-menu [role=listbox] .cm-menu-foot')]).toEqual([null, '↓ to choose', null])
  pressIn(behind, 'ArrowDown')
  expect([marked(behind), foot(behind)]).toEqual(['Table', null])
})
it('takes no time over many letters', async () => {
  const view = opened('¦')
  await typeIn(view, '/')
  const began = performance.now()
  view.dispatch({ changes: { from: 1, insert: `${'a'.repeat(23)}.` }, selection: { anchor: 25 }, userEvent: 'input.type' })
  expect(performance.now() - began).toBeLessThan(60)
  expect(rows(view)).toEqual([])
})

it('Esc leaves the / as it was typed, and the next letter opens nothing', async () => {
  const view = opened('a ¦')
  await typeIn(view, '/ta')
  expect(pressIn(view, 'Escape')).toBe(true)
  await typeIn(view, 'b')
  expect([now(view), rows(view)]).toEqual(['a /tab¦', []])
  await typeIn(view, '\n')
  expect(now(view)).toBe('a /tab\n¦')
})
it('comes again as letters go that nothing fitted, and goes as the cursor leaves it, or the focus', async () => {
  const view = opened('ab\n¦')
  await typeIn(view, '/tax')
  expect(rows(view)).toEqual([])
  view.dispatch({ changes: { from: 6, to: 7 }, userEvent: 'delete.backward' })
  expect(rows(view)).toEqual(['Table', 'Checklist'])
  view.dispatch({ selection: { anchor: 1 } })
  expect(rows(view)).toEqual([])
  view.dispatch({ selection: { anchor: 6 } })
  expect(rows(view)).toEqual([])
  await typeIn(view, ' /')
  expect(rows(view).length).toBeGreaterThan(5)
  view.contentDOM.blur()
  expect(rows(view)).toEqual([])
})
it('a click chooses, and the text keeps the focus', async () => {
  const view = opened('¦')
  await typeIn(view, '/')
  const row = view.dom.querySelectorAll<HTMLElement>('.cm-menu [role=option]')[4] as HTMLElement
  const press = new MouseEvent('mousedown', { bubbles: true, cancelable: true })
  row.dispatchEvent(press)
  row.click()
  expect([press.defaultPrevented, now(view), view.hasFocus]).toEqual([true, '- [ ] ¦', true])
})
describe('in a table', () => {
  const TABLE = '| a | b |\n|---|---|\n| 1 ¦| 2 |'
  it('it offers its rows and columns', async () => {
    expect(await offered(TABLE, '/')).toEqual(['Row below', 'Row above', 'Column after', 'Column before', 'Take out the row', 'Take out the column', 'Link'])
    expect(await offered('| a ¦|\n|---|', '/')).toEqual(['Row below', 'Row above', 'Column after', 'Column before', 'Link'])
  })
  it('Enter takes what fits in a cell that has no words yet', async () => {
    for (const [before, letters, after] of [['| a | b |\n|---|---|\n|  ¦|  |', '/column a', '| a | ¦ | b |\n|---| --- |---|\n|  |  |  |'], ['| a | b |\n|---|---|\n| 1 | ¦ |', '/row b', '| a | b |\n|---|---|\n| 1 |  |\n| ¦ |  |'], ['| a | b |\n|---|---|\n| 1 ¦|  |', '/row b', '| a | b |\n|---|---|\n| 1 /row b\n¦|  |']] as const) {
      const view = opened(before)
      await typeIn(view, `${letters}\n`)
      expect(now(view)).toBe(after)
      editorNow()?.close()
    }
  })
  it.each([
    ['/row b', '| a | b |\n|---|---|\n| 1 | 2 |\n| ¦ |  |'], ['/column a', '| a | ¦ | b |\n|---| --- |---|\n| 1 |  | 2 |'], ['/delete', '| a | b |\n|---|---|¦'], ['/link', '| a | b |\n|---|---|\n| 1 [[¦| 2 |'],
  ])('%s, ↓ and Enter: one step to take back', async (letters, after) => {
    const view = opened(TABLE)
    await typed(view, `${letters}↓\n`)
    expect(now(view)).toBe(after)
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe(TABLE.replace('¦', `${letters}¦`))
  })
})
it('File asks for files for that place, and what comes goes there though the text went on', async () => {
  const asks = vi.fn()
  const view = opened('a ¦', { takes: () => undefined, asks })
  await typed(view, '/file↓\n')
  expect([now(view), asks.mock.calls.length]).toEqual(['a ¦', 1])
  view.dispatch({ changes: { from: 0, insert: 'more, ' } })
  asks.mock.calls[0]?.[0].put('![[b.png]]')
  expect(now(view)).toBe('more, a ![[b.png]]¦')
})
