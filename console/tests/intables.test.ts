// Tables that stand in a list, in a quote and in both, and that are written in other ways (`cells.ts`):
// a row or a column that is put in and taken out again gives the same text. `¦` is the cursor.
import { forceParsing } from '@codemirror/language'
import type { EditorView } from '@codemirror/view'
import { describe, expect, it } from 'vitest'
import { columnAfter, columnBefore, type Edit, edited, rowAbove, rowBelow, rowsAndColumns, takeColumn, takeRow } from '../src/editor/cells'
import { cellsOf, tableAt } from '../src/editor/tables'
import { editorNow, now, opened, pressIn, useEditors } from './hands'

useEditors()
/** All of it is read before: on a slow machine a part may still be to come. */
const read = (view: EditorView) => { forceParsing(view, view.state.doc.length, 5000) }
const does = (view: EditorView, edit: Edit): void => {
  read(view)
  const change = edited(view.state, edit)
  if (!change) throw new Error(`nothing to do in ${now(view)}`)
  view.dispatch(change)
}
/** What each row holds, as the table at the cursor has it. */
function cellsNow(view: EditorView): string[][] {
  read(view)
  const { state } = view
  const table = tableAt(state, state.selection.main.head)
  if (!table) throw new Error(`no table at the cursor of ${state.doc.toString()}`)
  return table.starts.map((start, at) => cellsOf(state.doc.line(table.first + at).text, start).map(({ text }) => text))
}

describe('a table in a list', () => {
  const ITEM = '- one\n\n  | a | b |\n  |---|---|\n  | 1 | 2¦ |\n- two'
  it.each<[string, string, Edit | 'Tab', string]>([
    ['Tab at its end', ITEM, 'Tab', '- one\n\n  | a | b |\n  |---|---|\n  | 1 | 2 |\n  | ¦ |  |\n- two'],
    ['a row under it', ITEM, rowBelow, '- one\n\n  | a | b |\n  |---|---|\n  | 1 | 2 |\n  | ¦ |  |\n- two'],
    ['its head on the list’s sign: a column goes', '- | a | b |\n  |---|---|\n  | 1¦ | 2 |', takeColumn, '- | b |\n  |---|\n  ¦| 2 |'],
    ['a column after its first', '- | a¦ | b |\n  |---|---|\n  | 1 | 2 |', columnAfter, '- | a | ¦ | b |\n  |---| --- |---|\n  | 1 |  | 2 |'],
    ['one before its first', '- | a¦ | b |\n  |---|---|\n  | 1 | 2 |', columnBefore, '- | ¦ | a | b |\n  | --- |---|---|\n  |  | 1 | 2 |'],
    ['a row under its head', '1. | a¦ | b |\n   |---|---|', rowBelow, '1. | a | b |\n   |---|---|\n   | ¦ |  |'],
    ['a quote in a list', '- > | a | b |\n  > |---|---|\n  > | 1 | 2¦ |', 'Tab', '- > | a | b |\n  > |---|---|\n  > | 1 | 2 |\n  > | ¦ |  |'],
    ['a list in a quote', '> - | a | b |\n>   |---|---|\n>   | 1 | 2¦ |', 'Tab', '> - | a | b |\n>   |---|---|\n>   | 1 | 2 |\n>   | ¦ |  |'],
  ])('%s', (_name, before, edit, after) => {
    const view = opened(before)
    if (edit === 'Tab') expect(pressIn(view, 'Tab')).toBe(true)
    else does(view, edit)
    expect(now(view)).toBe(after)
    expect(cellsNow(view).length).toBeGreaterThan(1) // all of it is one table still
    pressIn(view, 'Ctrl+Z')
    expect(view.state.doc.toString()).toBe(before.replace('¦', ''))
  })
})
describe('Tab in a last row with too few cells', () => {
  it.each([['| c¦ |', '| c | ¦ |'], ['| An¦', '| An | ¦ |'], ['| c |  ¦', '| c | ¦ |  ']])('%s: makes the one that is missing', (row, after) => {
    const view = opened(`| a | b |\n|---|---|\n${row}`)
    expect(pressIn(view, 'Tab')).toBe(true)
    expect(now(view)).toBe(`| a | b |\n|---|---|\n${after}`)
    for (let i = 0; i < 3; i += 1) pressIn(view, 'Tab', { repeat: true })
    expect(now(view)).toBe(`| a | b |\n|---|---|\n${after}`)
    pressIn(view, 'Tab')
    expect(view.state.doc.lines).toBe(4)
  })
})
it('a cell that has no head is no column: none goes from there, and a new one comes before it', () => {
  const view = opened('| a | b |\n|---|---|\n| 1 | 2 | 3¦ |')
  expect([rowsAndColumns(view.state), edited(view.state, takeColumn)]).toEqual([{ row: true, column: false }, null])
  does(view, columnBefore)
  expect(now(view)).toBe('| a | b | ¦ |\n|---|---| --- |\n| 1 | 2 |  | 3 |')
})
it('the last column of a table with no signs at its edges is written with them: it would be a heading', () => {
  for (const [before, after] of [['a¦ | b\n--|:-:\n1 | 2\n3', '| b |\n| :-: |\n| 2 |\n|  |'], ['a | b¦\n--|--\n1 | 2', '| a |\n| -- |\n| 1 |'], ['- | a | b¦\n  |--|--\n  | 1 | 2', '- | a |\n  | -- |\n  | 1 |']]) {
    const view = opened(before as string)
    does(view, takeColumn)
    expect(view.state.doc.toString()).toBe(after)
    expect(cellsNow(view)[0]).toHaveLength(1)
    editorNow()?.close()
  }
})

it('a row or a column that is put in and taken out again gives the same text', () => {
  let seed = 58
  const any = <T>(...all: T[]): T => { seed = (seed * 1103515245 + 12345) % 2147483648; return all[Math.floor(seed / 2147483648 * all.length)] as T }
  // what a line begins with: of the head, and of the lines under it
  const places: [string, string][] = [['', ''], ['- ', '  '], ['1. ', '   '], ['> ', '> '], ['>', '>'], ['- - ', '    '], ['> - ', '>   '], ['- > ', '  > '], ['> 12) > ', '>     > '], ['- [ ] x\n\n  ', '  '], ['*\t', '\t'], ['  ', '  ']]
  const words = (): string => any<string>('a', 'b c', '', '\\|', '`x\\|y`', '**d**', '[[e]]', 'một', '\\\\')
  for (let i = 0; i < 60; i += 1) {
    const [lead, under] = any(...places)
    const [opens, closes] = [any(true, false), any(true, false)]
    const width = any(1, 2, 3, 4)
    if (width === 1 && !closes) continue // that is no table
    const gap = any(' ', '', '  ')
    const row = (cells: string[]) => `${opens ? `|${gap}` : ''}${cells.join(`${gap}|${gap}`)}${closes ? `${gap}|` : ''}`
    const head = Array.from({ length: width }, () => any('h', 'k l', 'một'))
    const rows = Array.from({ length: any(0, 1, 2, 4) }, () => {
      const cells = Array.from({ length: any(width, width, width + 1, Math.max(width - 1, 1)) }, words)
      if (!opens) cells[0] ||= 'x' // an empty one would be the sign that it begins with
      if (!closes) cells[cells.length - 1] ||= 'y'
      return row(cells)
    })
    const text = `${any('', 'before\n\n')}${lead}${[row(head), row(head.map((_, no) => (no || opens ? any('---', ':-:', '-', '--:') : any('---', ':-:', '--:')))), ...rows].join(`\n${under}`)}${any('', '\n\nafter')}`
    const view = opened(text)
    const first = text.split('\n').findIndex((line) => line.endsWith(row(head))) + 1
    const place = view.state.doc.line(first + any(0, ...rows.map((_, at) => at + 2)))
    const set = () => { view.dispatch({ selection: { anchor: place.to } }) }
    set()
    const before = cellsNow(view)
    const cells = before[place.number - first]?.length ?? 0 // the cursor is in the last of them
    const last = (before[0]?.length ?? 0) - 1
    for (const [put, take, where] of [[rowBelow, takeRow, null], [rowAbove, takeRow, null], [columnAfter, takeColumn, Math.min(cells - 1, last) + 1], [columnBefore, takeColumn, Math.min(cells - 1, last + 1)]] as const) {
      set()
      does(view, put)
      const after = cellsNow(view)
      const said = `${JSON.stringify(text)} -> ${JSON.stringify(view.state.doc.toString())}`
      if (where === null) expect(after.length, said).toBe(before.length + 1)
      else {
        // every cell is under its head as before, and the new ones are empty
        expect(after.map((all) => all.filter((_, no) => no !== where)), said).toEqual(before)
        expect(after.every((all, no) => no === 1 || !all[where]), said).toBe(true)
      }
      does(view, take)
      expect(view.state.doc.toString(), said).toBe(text)
    }
    editorNow()?.close()
  }
})
