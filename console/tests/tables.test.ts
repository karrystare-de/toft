// What helps to write a table: Tab, rows and columns (`cells.ts`), and a range from Excel (`sheets.ts`).
// `¦` is the cursor.
import type { EditorView } from '@codemirror/view'
import { describe, expect, it, vi } from 'vitest'
import { columnAfter, columnBefore, type Edit, edited, rowAbove, rowBelow, rowsAndColumns, takeColumn, takeRow } from '../src/editor/cells'
import { rowsOf } from '../src/editor/sheets'
import { clipOf } from '../src/gridcopy'
import { editorNow, now, opened, pressIn, useEditors } from './hands'

useEditors()
/** Do it, as the `/` menu does; false when it changes nothing. */
const does = (view: EditorView, edit: Edit): boolean => {
  const now = edited(view.state, edit)
  if (now) view.dispatch(now)
  return !!now
}
const HEAD = '| a | bb |\n|:--|---|'

describe('Tab', () => {
  it('goes from cell to cell, behind the words of each, and to a new row behind the last', () => {
    const view = opened(`${HEAD}\n| 1  |  |\n| **2** | [[x]]|`.replace('| a', '¦| a'))
    const seen: string[] = []
    for (let i = 0; i < 6; i += 1) {
      expect(pressIn(view, 'Tab')).toBe(true)
      seen.push(now(view).split('\n').find((line) => line.includes('¦')) ?? '')
    }
    expect(seen).toEqual(['| a | bb¦ |', '| 1¦  |  |', '| 1  | ¦ |', '| **2**¦ | [[x]]|', '| **2** | [[x]]¦|', '| ¦ |  |'])
    expect(now(view)).toBe(`${HEAD}\n| 1  |  |\n| **2** | [[x]]|\n| ¦ |  |`)
    pressIn(view, 'Ctrl+Z')
    expect(view.state.doc.toString()).toBe(`${HEAD}\n| 1  |  |\n| **2** | [[x]]|`)
  })
  it('with Shift goes back, and leaves the text before the first cell', () => {
    const view = opened(`${HEAD}\n| 1 | 2¦ |`)
    const seen: string[] = []
    while (pressIn(view, 'Shift+Tab')) seen.push(now(view).split('\n').find((line) => line.includes('¦')) ?? '')
    expect(seen).toEqual(['| 1¦ | 2 |', '| a | bb¦ |', '| a¦ | bb |'])
    expect(view.state.doc.toString()).toBe(`${HEAD}\n| 1 | 2 |`)
  })
  it('makes one row when it is held, and none in a text that is read-only', () => {
    const view = opened(`${HEAD}\n| 1 | 2¦ |`)
    pressIn(view, 'Tab')
    for (let i = 0; i < 5; i += 1) pressIn(view, 'Tab', { repeat: true })
    expect(view.state.doc.toString()).toBe(`${HEAD}\n| 1 | 2 |\n|  |  |`)
    editorNow()?.close()
    const fixed = opened(`${HEAD}\n| 1¦ | 2 |`, { readOnly: true })
    expect([pressIn(fixed, 'Tab'), pressIn(fixed, 'Tab'), fixed.state.doc.lines]).toEqual([true, false, 3])
  })
  it('leaves the text outside of a table, and in one after Esc, however long that is ago', async () => {
    const view = opened(`a¦\n\n${HEAD}\n| 1 | 2 |\n`)
    expect(pressIn(view, 'Tab')).toBe(false)
    view.dispatch({ selection: { anchor: 5 } })
    pressIn(view, 'Escape')
    await Promise.resolve()
    const later = Date.now() + 60_000
    const clock = Date.now
    Date.now = () => later
    try {
      expect([pressIn(view, 'Tab'), pressIn(view, 'Shift+Tab')]).toEqual([false, false])
      pressIn(view, 'ArrowRight') // and is in the table again
      expect(pressIn(view, 'Tab')).toBe(true)
      pressIn(view, 'Escape')
      await Promise.resolve()
      view.contentDOM.blur()
      view.focus()
      expect(pressIn(view, 'Tab')).toBe(true) // also after it was left
    } finally {
      Date.now = clock
    }
  })
  it('knows the cells of a table in a quote, and of one with no outer signs', () => {
    const quoted = opened('> | a¦ | b |\n> |---|---|')
    pressIn(quoted, 'Tab')
    pressIn(quoted, 'Tab')
    expect(now(quoted)).toBe('> | a | b |\n> |---|---|\n> | ¦ |  |')
    editorNow()?.close()
    const bare = opened('a¦ | b\n--|--\n1 | 2')
    pressIn(bare, 'Tab')
    expect(now(bare)).toBe('a | b¦\n--|--\n1 | 2')
  })
})

describe('a row or a column', () => {
  const ROWS = '| a | b |\n|---|:-:|\n| 1 | 2 |\n| 3 |'
  it.each([
    ['a row under the cursor', rowBelow, ROWS.replace('1', '1¦'), '| a | b |\n|---|:-:|\n| 1 | 2 |\n| ¦ |  |\n| 3 |'], ['one over it', rowAbove, ROWS.replace('1', '1¦'), '| a | b |\n|---|:-:|\n| ¦ |  |\n| 1 | 2 |\n| 3 |'],
    ['the first under the head', rowBelow, ROWS.replace('a', 'a¦'), '| a | b |\n|---|:-:|\n| ¦ |  |\n| 1 | 2 |\n| 3 |'], ['also when it is asked for over it', rowAbove, ROWS.replace('a', 'a¦'), '| a | b |\n|---|:-:|\n| ¦ |  |\n| 1 | 2 |\n| 3 |'],
    ['a column after the cursor', columnAfter, ROWS.replace('1', '1¦'), '| a | ¦ | b |\n|---| --- |:-:|\n| 1 |  | 2 |\n| 3 |  |'], ['one after the last', columnAfter, ROWS.replace('2', '2¦'), '| a | b | ¦ |\n|---|:-:| --- |\n| 1 | 2 |  |\n| 3 |'],
    ['one before the first', columnBefore, ROWS.replace('3', '3¦'), '| ¦ | a | b |\n| --- |---|:-:|\n|  | 1 | 2 |\n|  | 3 |'],
    ['one in a table with no outer signs', columnAfter, 'a | b¦\n--|--\n1 | 2', 'a | b | ¦ |\n--|-- | ---\n1 | 2'], ['before its first', columnBefore, 'a¦ | b\n--|--\n1 | 2', '| ¦ | a | b\n--- | --|--\n|  | 1 | 2'],
    ['a row that goes', takeRow, ROWS.replace('1', '1¦'), '| a | b |\n|---|:-:|¦\n| 3 |'], ['a column that goes', takeColumn, ROWS.replace('1', '1¦'), '| b |\n|:-:|\n¦| 2 |\n|'], ['the last one', takeColumn, ROWS.replace('b', '¦b'), '| a ¦|\n|---|\n| 1 |\n| 3 |'],
    ['one with no outer signs', takeColumn, '¦a | b\n--|--\n1 | 2', '¦| b |\n| -- |\n| 2 |'],
  ])('%s: nothing else is written anew', (_what, edit, before, after) => {
    const view = opened(before)
    expect(does(view, edit)).toBe(true)
    expect(now(view)).toBe(after)
    pressIn(view, 'Ctrl+Z')
    expect(view.state.doc.toString()).toBe(before.replace('¦', ''))
  })
  it('that can’t be is not there: the head stays, and so does the last column', () => {
    const cases: [string, unknown][] = [['a¦', null], [ROWS.replace('a', 'a¦'), { row: false, column: true }], [ROWS.replace('3', '3¦'), { row: true, column: true }], ['| a¦ |\n|---|\n', { row: false, column: false }]]
    for (const [text, want] of cases) {
      const view = opened(text)
      expect(rowsAndColumns(view.state)).toEqual(want)
      if (!want) expect([rowBelow, rowAbove, columnAfter, columnBefore, takeRow, takeColumn].map((edit) => does(view, edit))).toEqual(Array(6).fill(false))
      editorNow()?.close()
    }
    const head = opened(ROWS.replace('a', 'a¦'), { readOnly: true })
    expect([rowBelow, columnAfter, takeColumn].map((edit) => does(head, edit))).toEqual([false, false, false])
  })
})

// -- a paste ------------------------------------------------------------------------------------

/** What Excel puts on the clipboard, with what it writes around its cells. */
const excel = (rows: string, words = 'a\tb') => ({
  'text/html': `<html xmlns:v="urn:schemas-microsoft-com:vml" xmlns:x="urn:schemas-microsoft-com:office:excel">\r\n<head>\r\n<meta name=ProgId content=Excel.Sheet>\r\n<style>\r\n<!--table {mso-displayed-decimal-separator:"\\,";}\r\n.xl65 {mso-number-format:"\\@";}--></style>\r\n</head>\r\n<body link="#0563C1" vlink="#954F72">\r\n\r\n<table border=0 cellpadding=0 cellspacing=0 width=192>\r\n<!--StartFragment-->\r\n <col width=64 span=3 style='width:48pt'>\r\n${rows}\r\n<!--EndFragment-->\r\n</table>\r\n\r\n</body>\r\n\r\n</html>\r\n`,
  'text/plain': words,
})
const row = (...cells: string[]) => ` <tr height=20 style='height:15.0pt'>\r\n${cells.map((cell) => (cell.startsWith('<td') ? cell : `  <td class=xl65 align=right width=64\r\n  style='width:48pt'>${cell}</td>`)).join('\r\n')}\r\n </tr>`
/** Paste it; false when the editor took it as text. */
function paste(view: EditorView, data: Record<string, string>, files: File[] = []): boolean {
  const before = view.state.doc.toString()
  const event = new Event('paste', { bubbles: true, cancelable: true })
  const types = [...Object.keys(data), ...(files.length ? ['Files'] : [])]
  Object.assign(event, { clipboardData: { types, getData: (type: string) => data[type] ?? '', files, items: [] } })
  view.contentDOM.dispatchEvent(event)
  return event.defaultPrevented && view.state.doc.toString() !== before
}
const RANGE = excel([row('Name', 'Rows'), row('orders', '1.200,5')].join('\r\n'), 'Name\tRows\r\norders\t1.200,5\r\n')
const TABLE = '| Name | Rows |\n| --- | --- |\n| orders | 1.200,5 |'

describe('a range from Excel', () => {
  it('comes as a table, also with the picture that Excel puts beside it, and goes with one step', () => {
    const view = opened('¦', { takes: () => { throw new Error('the picture') } })
    expect(paste(view, RANGE, [new File(['x'], 'image.png', { type: 'image/png' })])).toBe(true)
    expect(now(view)).toBe(`${TABLE}¦`)
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('¦')
  })
  it.each([
    ['between words', 'one ¦two\n', `one \n\n${TABLE}¦\n\ntwo\n`], ['in the place of what is picked', 'one\n\n«two\n»\nthree', `one\n\n${TABLE}¦\n\nthree`], ['on a line that is free', 'one\n¦\ntwo', `one\n\n${TABLE}¦\n\ntwo`],
    ['between free lines', 'one\n\n¦\n\ntwo', `one\n\n${TABLE}¦\n\ntwo`], ['in a quote', '> one\n> ¦', `> one\n> \n> ${TABLE.replace(/\n/g, '\n> ')}¦`], ['after a heading', '## one¦', `## one\n\n${TABLE}¦`],
  ])('stands apart from the words: %s', (_what, before, after) => {
    const view = opened(before)
    paste(view, RANGE)
    expect(now(view)).toBe(after)
  })
  it('in a table comes as rows of it, under the cursor’s or into an empty one', () => {
    const view = opened('| a | b | c |\n|---|---|---|\n| 1¦ | 2 | 3 |\n| 4 | 5 | 6 |')
    paste(view, RANGE)
    expect(now(view)).toBe('| a | b | c |\n|---|---|---|\n| 1 | 2 | 3 |\n| Name | Rows |  |\n| orders | 1.200,5 |  |¦\n| 4 | 5 | 6 |')
    editorNow()?.close()
    const empty = opened('| a | b |\n|---|---|\n| ¦ |  |')
    paste(empty, RANGE)
    expect(now(empty)).toBe('| a | b |\n|---|---|\n| Name | Rows |\n| orders | 1.200,5 |¦')
    editorNow()?.close()
    const head = opened('| a¦ | b |\n|---|---|')
    paste(head, RANGE)
    expect(now(head)).toBe('| a | b |\n|---|---|\n| Name | Rows |\n| orders | 1.200,5 |¦')
  })
  it('stays text in code, as text alone, and where the text is read-only nothing comes', () => {
    for (const [text, data] of [['```\n¦\n```', RANGE], ['a `b¦c`', RANGE], ['¦', { 'text/plain': RANGE['text/plain'] }]] as const) {
      const view = opened(text)
      paste(view, data)
      expect(view.state.doc.toString()).toContain('Name\tRows\norders\t1.200,5\n')
      editorNow()?.close()
    }
    const view = opened('a¦', { readOnly: true })
    paste(view, RANGE)
    expect(now(view)).toBe('a¦')
  })
  it('of one cell in sight is its text too, with rows that a filter hides', () => {
    const view = opened('¦')
    paste(view, excel(`${row('<span style="mso-spacerun:yes">\u00a0\u00a0 </span>007')}<tr style='display:none'><td>1</td></tr>`, '   007\r\n'))
    expect(now(view)).toBe('   007¦')
  })
  it.each([
    ['a sign of a table', row('one | two'), 'one | two\r\n', 'one | two'], ['two blanks', row('a<span style="mso-spacerun:yes">\u00a0 </span>b'), 'a  b\r\n', 'a  b'],
    ['blanks before it', row('<span style="mso-spacerun:yes">\u00a0\u00a0 </span>007'), '   007\r\n', '   007'],
    ['several lines, for which Excel writes quotes', row('SELECT "a"<br>\r\n<span style="mso-spacerun:yes">\u00a0\u00a0\u00a0 </span>FROM b'), '"SELECT ""a""\n    FROM b"\r\n', 'SELECT "a"\n    FROM b'],
    ['quotes of its own', row('"a"'), '"a"\r\n', '"a"'], ['quotes of its own around lines', row('"a<br>b"'), '"""a\nb"""\r\n', '"a\nb"'],
    ['quotes of a page, which writes none', row('"Hello,<br>it failed"'), '"Hello,\nit failed"', '"Hello,\nit failed"'],
    ['the layout of a mail', '<tr><td><p>Hello,</p><p>it failed:</p><pre>ORA-00942\n  at line 3</pre></td></tr>', 'Hello,\n\nit failed:\n\nORA-00942\n  at line 3', 'Hello,\n\nit failed:\n\nORA-00942\n  at line 3'],
  ])('of one cell alone is its text, with none of what stands around it for a table: %s', (_what, cell, words, want) => {
    const view = opened('x ¦y')
    paste(view, excel(cell, words))
    expect(now(view)).toBe(`x ${want}¦y`)
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('x ¦y')
  })
  it('of one cell that toft copied is the value itself, also with a line end behind it', () => {
    const clip = clipOf([{ name: 'said', type: 'string', kind: 'text' }] as never, [['  a\n b\n']], false)
    const view = opened('¦')
    paste(view, { 'text/html': clip.html, 'text/plain': clip.text })
    expect(now(view)).toBe('  a\n b\n¦')
  })
  it.each([
    ['lines of code beside their numbers', '<tr><td><pre>1\n2\n3</pre></td><td><pre>def f(a):\n    if a:\n        return 1</pre></td></tr>'], ['a cell with code', `${row('Job', 'SQL')}${row('load', '<pre>SELECT a</pre>')}`],
    ['a diff', ['def f(a):', '    if a:'].map((line, at) => `<tr><td style="white-space: normal">${at}</td><td><span style="color: red; white-space: pre">${line}</span></td></tr>`).join('')],
    ['the same as Edge 114 and later write it', '<tr><td>1</td><td><code style="white-space-collapse: preserve;">a\n  b</code></td></tr>'], ['a page that is laid out by a table', '<tr><td><h2>News</h2></td><td>more</td></tr>'],
  ])('with %s is no table: its text comes', (_what, rows) => {
    const view = opened('¦')
    paste(view, excel(rows, 'the text\n  of it'))
    expect(now(view)).toBe('the text\n  of it¦')
    editorNow()?.close()
    const named = opened('¦')
    paste(named, { 'text/html': '<table role="presentation"><tr><td>a</td><td>b</td></tr></table>', 'text/plain': 'a\tb' })
    expect(now(named)).toBe('a\tb¦')
  })
  it.each([
    ['a sign of a table, and a line break', row('a|b\\|c', 'one<br>two'), '| a\\|b\\\\\\|c | one<br>two |'], ['a formula’s sign', row('=1+1', '-3'), '| =1+1 | -3 |'], ['an empty column', row('a', '<td></td>', 'c'), '| a |  | c |'],
    ['cells made into one', row('<td colspan=2 rowspan=2>a</td>', 'b') + row('c') + row('d', 'e', 'f'), '| a |  | b |\n| --- | --- | --- |\n|  |  | c |\n| d | e | f |'],
    ['a text that Excel writes over several lines', row('one\r\n  two<span style="mso-spacerun:yes">\u00a0\u00a0 </span>three', '1\u00a0200'), '| one two   three | 1\u00a0200 |'],
    ['words in blocks of their own', row('Hello,<div>it</div> failed:<ul><li>one</li><li><p>two</p></li></ul>three', '<p>a<br></p>\r\n<p>b</p>'), '| Hello,<br>it<br>failed:<br>one<br>two<br>three | a<br>b |'],
    ['blanks that count', row('a<br>\r\n  <span style="mso-spacerun:yes">\u00a0\u00a0 </span>b', 'x\u00a0\u00a0y', ' z ', 'p<span style="mso-spacerun:yes">   </span>q'), '| a<br>   b | x  y | z | p   q |'], ['blanks of a page that is laid out in lines', '<tr><td style="white-space: pre-wrap">a b</td><td>c\r\n   d</td></tr>', '| a b | c d |'],
    ['signs of HTML', row('&lt;b&gt; &amp;amp;', '<font class="font5">x</font>'), '| <b> &amp; | x |'], ['rows of other lengths', row('a', 'b') + row('c'), '| a | b |\n| --- | --- |\n| c |  |'],
    ['the row that Excel ends with', `${row('a', 'b')}<![if supportMisalignedColumns]><tr height=0 style='display:none'><td width=64></td><td></td></tr><![endif]>`, '| a | b |'],
  ])('with %s keeps it', (_what, cells, want) => {
    const view = opened('¦')
    paste(view, excel(cells))
    const [head, rule, ...rows] = view.state.doc.toString().split('\n')
    expect([head, ...(want.includes('---') ? [rule] : []), ...rows].join('\n')).toBe(want)
  })
  it('is as toft copies its own results, to the last space', () => {
    const clip = clipOf([{ name: 'id', type: 'int64', kind: 'number' }, { name: 'said', type: 'string', kind: 'text' }] as never, [['1', 'a  |\n b'], ['2', null], ['3', '"x"\ty']], true)
    const view = opened('¦')
    paste(view, { 'text/html': clip.html, 'text/plain': clip.text })
    expect(view.state.doc.toString()).toBe('| id | said |\n| --- | --- |\n| 1 | a  \\|<br> b |\n| 2 |  |\n| 3 | "x"\ty |')
  })
  it('is one table and nothing besides: part of a page is not, nor code from an editor', () => {
    for (const html of ['<p>one</p><table><tr><td>a<td>b</table>', '<table><tr><td><table><tr><td>a<td>b</table></table>', '<div><span>a</span>\t<span>b</span></div>', '<table></table>', '<table><tr><td> <td></table>', '']) expect(rowsOf(html)).toBeNull()
    const view = opened('¦')
    paste(view, { 'text/html': '<div>if a:</div><div>\tb</div>', 'text/plain': 'if a:\r\n\tb' })
    expect(now(view)).toBe('if a:\n\tb¦')
  })
  it('runs nothing, and asks for nothing', () => {
    expect(rowsOf('<table><tr><td>a<img src="https://example.com/x.png" onerror="window.ran = 1"><script>window.ran = 1</script><td>b</table>')).toEqual([['a', 'b']])
    expect('ran' in window).toBe(false)
  })
  it('comes under a row that is filled in part, and all its words stay', () => {
    const view = opened('| a | b |\n|---|---|\n| 1¦ |  |\n|  | 2 |')
    paste(view, RANGE)
    expect(now(view)).toBe('| a | b |\n|---|---|\n| 1 |  |\n| Name | Rows |\n| orders | 1.200,5 |¦\n|  | 2 |')
  })
  it('in a table of a list or a quote stands under its rows', () => {
    for (const [text, lead] of [['- | a | b |\n  |---|---|\n  | 1 | 2¦ |', '  '], ['> - | a | b |\n>   |---|---|\n>   | 1 | 2¦ |', '>   ']] as const) {
      const view = opened(text)
      paste(view, RANGE)
      expect(now(view)).toBe(`${text.replace('¦', '')}\n${lead}| Name | Rows |\n${lead}| orders | 1.200,5 |¦`)
      editorNow()?.close()
    }
  })
  it('of 5,000 rows is there in a moment', () => {
    const view = opened('one\n\n¦')
    const clip = clipOf(['a', 'b', 'c', 'd'].map((name) => ({ name, type: 'string', kind: 'text' })) as never, Array.from({ length: 5000 }, (_, at) => [`row ${at}`, 'x', 'y | z', '4']), true)
    const began = performance.now()
    paste(view, { 'text/html': clip.html, 'text/plain': clip.text })
    expect([view.state.doc.lines, view.state.doc.line(5004).text]).toEqual([5004, '| row 4999 | x | y \\| z | 4 |'])
    expect(performance.now() - began).toBeLessThan(5000)
  })
})

describe('what is pasted into a cell', () => {
  const HERE = '| a | b |\n|---|---|\n| 1¦ | 2 |'
  const text = (words: string) => ({ 'text/plain': words })
  it.each([
    ['one cell with a sign of a table', excel(row('a|b'), 'a|b\r\n'), 'a\\|b'], ['one with a line end', excel(row('a<br>b'), '"a\nb"\r\n'), 'a<br>b'],
    ['words from elsewhere', text('x|y\\|z'), 'x\\|y\\\\\\|z'], ['lines from elsewhere', text('one\r\n  two\n\nthree\n'), 'one<br>  two<br><br>three'], ['a tab', text('a\tb'), 'a\tb'], ['a word', text('word'), 'word'],
    ['a table of layout', { 'text/html': '<table><tr><td>a<pre>b\n c</pre></table>', 'text/plain': 'a\nb\n c' }, 'a<br>b<br> c'],
  ])('stays in it: %s', (_what, data, want) => {
    const view = opened(HERE)
    paste(view, data)
    expect(now(view)).toBe(HERE.replace('¦', `${want}¦`))
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe(HERE)
  })
  it.each([
    ['in a cell of its head', '| a¦ | b |\n|---|---|', true], ['in place of what is picked', '| a | b |\n|---|---|\n| «1» | 2 |', true], ['in one with no outer signs', 'a | b\n---|---\n1 | 2¦', true], ['at the start of one', 'a | b\n---|---\n¦1 | 2', true],
    ['in a list', '- | a | b |\n  |---|---|\n  | 1¦ | 2 |', true], ['before the first sign of a row', '| a | b |\n|---|---|\n¦| 1 | 2 |', false], ['behind the last one', '| a | b |\n|---|---|\n| 1 | 2 |¦', false],
    ['on the line under the head', '| a | b |\n|--¦-|---|\n| 1 | 2 |', false], ['in words', 'one ¦two', false], ['in code', '```\n| a | b |\n|---|---|\n| 1¦ | 2 |\n```', false],
  ])('and only there: %s', (_what, before, is) => {
    const view = opened(before)
    paste(view, text('x|y\nz'))
    expect(now(view)).toBe(before.replace(/«.*»|¦/, is ? 'x\\|y<br>z¦' : 'x|y\nz¦'))
  })
  it('comes in letter for letter when it is out of a table here, copied or cut, with something picked or not', () => {
    const copied = (view: EditorView, what: 'copy' | 'cut') => {
      const event = new Event(what, { bubbles: true, cancelable: true })
      let words = ''
      Object.assign(event, { clipboardData: { clearData: () => undefined, setData: (_type: string, data: string) => { words = data } } })
      view.contentDOM.dispatchEvent(event)
      return words
    }
    for (const [what, cell] of [['copy', 'x\\|y'], ['cut', 'z\\|']] as const) { // two texts: the last one is remembered
      const view = opened(`| a | b |\n|---|---|\n| «${cell}» | 2 |\n| 3 | 4 |`)
      const words = copied(view, what)
      view.dispatch({ selection: { anchor: view.state.doc.toString().indexOf('3') + 1 } })
      paste(view, text(words.replace(/\n/g, '\r\n')))
      expect(now(view)).toBe(`| a | b |\n|---|---|\n| ${what === 'cut' ? '' : cell} | 2 |\n| 3${cell}¦ | 4 |`)
      editorNow()?.close()
    }
    const rows = opened('| a | b |\n|---|---|\n| 1¦ | 2 |')
    paste(rows, text(copied(rows, 'copy')))
    expect(now(rows)).toBe('| a | b |\n|---|---|\n| 1 | 2 |\n| 1¦ | 2 |') // the row, as in every editor
    editorNow()?.close()
    const words = opened('«x|y»\n\n| a | b |\n|---|---|')
    const bar = copied(words, 'copy')
    words.dispatch({ selection: { anchor: words.state.doc.toString().indexOf('b') } })
    paste(words, text(bar))
    expect(now(words)).toBe('x|y\n\n| a | x\\|y¦b |\n|---|---|')
  })
  const dropIn = (view: EditorView) => (words: string, at: number) => {
    vi.spyOn(view, 'posAtCoords').mockReturnValue(at)
    const event = new Event('drop', { bubbles: true, cancelable: true })
    Object.assign(event, { dataTransfer: { types: ['text/plain'], files: [], getData: () => words }, clientX: 1, clientY: 1 })
    view.contentDOM.dispatchEvent(event)
  }
  it('and when it is dragged out of a table here', () => {
    const view = opened('| a | b |\n|---|---|\n| «p\\|q» | 2 |')
    const drags = new Event('dragstart', { bubbles: true, cancelable: true })
    Object.assign(drags, { dataTransfer: { setData: () => undefined, setDragImage: () => undefined } })
    view.contentDOM.dispatchEvent(drags)
    dropIn(view)('p\\|q', view.state.doc.toString().indexOf('2') + 1)
    expect(view.state.doc.line(3).text).toContain('2p\\|q |')
  })
  it('so is what is dropped there, wherever the cursor is', () => {
    const view = opened('¦one\n\n| a | b |\n|---|---|\n| 1 | 2 |')
    const drop = dropIn(view)
    drop('x|y', view.state.doc.toString().indexOf('1') + 1)
    expect(view.state.doc.line(5).text).toBe('| 1x\\|y | 2 |')
    drop('x|y', 0)
    expect(view.state.doc.line(1).text).toBe('x|yone')
    drop('z', view.state.doc.toString().indexOf('2') + 1)
    view.dispatch({ selection: { anchor: 0 } })
    paste(view, text('|')) // goes to the cursor again
    expect(view.state.doc.line(1).text).toBe('|x|yone')
  })
})
