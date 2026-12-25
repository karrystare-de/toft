// What a copy of cells puts on the clipboard (`gridcopy.ts`): a table that says of each cell what it is, for
// Excel, and a text with tabs. What Excel makes of the table is Microsoft's word; that the table says it is
// tested here, by the browser's own reader of HTML.
import { expect, it } from 'vitest'
import type { GridColumn } from '../src/components/DataGrid.vue'
import { clipOf, notedOf } from '../src/gridcopy'
import { visible } from '../src/text'

const column = (kind: string, type = '', name = 'C'): GridColumn => ({ name, type, kind })
const TEXT = column('text', 'string')
const NUMBER = column('number', 'int64')
/** One cell of the table, by its class and what it holds. */
function cell(of: GridColumn, text: string | null) {
  const [found] = cellsOf(clipOf([of, TEXT], [[text, 'x']], false).html)
  return found
}
function cellsOf(html: string) {
  const page = new DOMParser().parseFromString(html, 'text/html')
  const formats = Object.fromEntries([...html.matchAll(/\.(x\w){mso-number-format:"((?:\\.|[^"])*)"}/g)].map(([, name, format]) => [name, format?.replace(/\\/g, '')]))
  return [...page.querySelectorAll('td')].map((one) => ({
    text: one.textContent, format: formats[one.className] ?? null, number: one.getAttribute('x:num'), whole: one.getAttribute('x:str'), breaks: one.querySelectorAll('br').length,
  }))
}
/** A text with tabs, as Excel and every other table reads it. */
function read(text: string): string[][] {
  const lines: string[][] = [['']]
  for (const [all, quoted, plain, mark] of text.matchAll(/(?<=^|\t|\r\n)"((?:[^"]|"")*)"|([^\t\r\n]+)|(\t|\r\n)/g)) {
    const line = lines.at(-1) as string[]
    if (mark === '\t') line.push('')
    else if (mark) lines.push([''])
    else line[line.length - 1] += quoted?.replace(/""/g, '"') ?? plain ?? all
  }
  return lines
}

it.each(['=1+1', '+1', '-1', '@SUM(A1)', '=cmd|"/c calc"!A1', '007', '1.5', '2026-12-01', 'true', '1/2', '12345678901234567890', "'x"])('the text %s arrives as text, and runs nothing', (text) => {
  expect(cell(TEXT, text)).toMatchObject({ text, format: '@', number: null })
})
it('a name of a column is text too, whatever it begins with', () => {
  const { html, text } = clipOf([column('number', 'int64', '=1+1'), column('text', '', '<b>')], [['1', 'a']], true)
  expect(cellsOf(html).slice(0, 2)).toMatchObject([{ text: '=1+1', format: '@' }, { text: '<b>', format: '@' }])
  expect(read(text)).toEqual([['=1+1', '<b>'], ['1', 'a']])
})
it('a number is a number, also where a comma stands before its fraction', () => {
  expect(cell(NUMBER, '-5')).toMatchObject({ text: '-5', format: null })
  expect(cell(column('number', 'decimal128(10, 2)'), '-1.50')).toMatchObject({ text: '-1.50', number: '-1.50', format: null })
  expect(cell(column('number', 'double'), '1e-7')).toMatchObject({ number: '1e-7', format: null })
  expect(cell(NUMBER, '123456789012345')).toMatchObject({ text: '123456789012345', format: '0' }) // and not 1.23457E+14
  expect(cell(column('number', 'double'), 'NaN')).toMatchObject({ text: 'NaN', format: '@' })
})
it('a column with a number of more than 15 digits arrives as text, all of it, and it is said', () => {
  const id = column('number', 'int64', 'ORDER_REF')
  const clip = clipOf([id, NUMBER], [['9007199254740993', '1'], ['12', '2']], false)
  expect(cellsOf(clip.html).map(({ text, format }) => [text, format])).toEqual([['9007199254740993', '@'], ['1', null], ['12', '@'], ['2', null]])
  expect(notedOf(clip)).toBe('ORDER_REF has numbers of more than 15 digits, which Excel would round: the column arrives as text.')
})
it.each([['100000000000000000000', false], ['0.000000000000000012', false], ['-123456789012345', false], ['12345678901234.50', false], ['1234567890123456', true], ['0.1234567890123456', true]])('of %s Excel keeps every digit: %s', (text, isLong) => {
  expect(clipOf([column('number', 'decimal128(38, 18)')], [[text]], false).asText.length > 0).toBe(isLong)
})
it('a floating number stays one, with all its digits, and that Excel rounds it is said', () => {
  const clip = clipOf([column('number', 'double', 'RATIO')], [['0.30000000000000004'], ['1.5']], false)
  expect(cellsOf(clip.html)[0]).toMatchObject({ number: '0.30000000000000004', format: null })
  expect(notedOf(clip)).toBe('RATIO has numbers of more than 15 digits: Excel rounds them.')
})
it.each(['halffloat', 'float', 'double', 'FLOAT', 'DOUBLE'])('%s, in Arrow’s name or a pipeline’s, is a floating number: rounded, and not made text', (type) => {
  const { asText, rounded } = clipOf([column('number', type)], [['0.30000000000000004']], false)
  expect([asText, rounded]).toEqual([[], ['C']])
})
it('a day and a moment are Excel’s own, in the words they were in; one with a zone, or finer than it keeps, is text', () => {
  const at = column('time', 'timestamp[us]')
  expect(cell(at, '2026-12-01')).toMatchObject({ text: '2026-12-01', format: 'yyyy-mm-dd' })
  expect(cell(at, '2026-12-01 09:05:07')).toMatchObject({ text: '2026-12-01 09:05:07', format: 'yyyy-mm-dd hh:mm:ss' })
  expect(cell(at, '2026-12-01 09:05:07.25')).toMatchObject({ text: '2026-12-01 09:05:07.25', format: 'yyyy-mm-dd hh:mm:ss.000' })
  for (const other of ['2026-12-01 09:05:07+01:00', '2026-12-01 09:05:07.123456', '1899-12-31', '0099-01-01', '-1 day 09:05:07', '09:05:07', '1 s from 1970-01-01']) expect(cell(at, other), other).toMatchObject({ text: other, format: '@' })
})
it('a tab, a line break, a quote and spaces are in the cell, and nothing in it is HTML', () => {
  const texts = ['a\tb', 'two\nlines', 'two\r\nlines', '"quoted"', 'say "x"', '  two  spaces ', '<b>&amp;</b>', '\t=1+1', '"', 'x\n']
  const clip = clipOf([TEXT, TEXT], texts.map((text) => [text, '|']), false)
  const cells = cellsOf(clip.html).filter((_, at) => at % 2 === 0)
  for (const [at, text] of texts.entries()) {
    expect(cells[at]?.format).toBe('@')
    if (/^\s|\s$|\s\s|[\t\n]/.test(text)) expect(cells[at]?.whole).toBe(text)
    else expect(cells[at]).toMatchObject({ text, whole: null })
  }
  expect(cells[1]?.breaks).toBe(1)
  expect(clip.html).toContain('br{mso-data-placement:same-cell}') // or each line would be a row
  expect(clip.html).toContain('xmlns:x="urn:schemas-microsoft-com:office:excel"') // whose words `x:num` and `x:str` are
  expect(read(clip.text)).toEqual(texts.map((text) => [text, '|']))
})
it.each(['one\rtwo', 'one\r\ntwo', 'one\ntwo'])('%j is two lines of one cell', (text) => {
  expect(cell(TEXT, text)).toMatchObject({ breaks: 1, whole: text })
})
it('a null and an empty text are both an empty cell', () => {
  const clip = clipOf([TEXT, NUMBER, TEXT], [[null, null, ''], ['', '1', null]], false)
  expect(clip.text).toBe('\t\t\r\n\t1\t')
  expect(cellsOf(clip.html).map(({ text }) => text)).toEqual(['', '', '', '', '1', ''])
})
it('one cell alone is its value, with no quotes round it', () => {
  expect(clipOf([TEXT], [['a "b"\n\tc']], false).text).toBe('a "b"\n\tc')
  expect(clipOf([TEXT], [['"x"']], false).text).toBe('"x"')
  expect(clipOf([TEXT], [['"x"']], true).text).toBe('C\r\n"""x"""')
})
it.each([
  ['=1+1', true], ['+1+1', true], ['-1+1', true], ['@SUM(A1)', true], ['\t=1+1', true], ['\r=1+1', true], ['\n+A1', true], ['-A1', true],
  ['-5', false], ['-', false], ['1+1', false], ['a=b', false], ['\ta', false],
])('that a paste of the text alone would run %j is said: %s', (text, runs) => {
  expect(clipOf([TEXT], [[text], ['x']], false).formulas).toEqual(runs ? ['C'] : [])
})
it('the name of a column that is said shows what the eye can’t see in it', () => {
  expect(notedOf(clipOf([column('number', 'int64', 'I\u202eD')], [['1234567890123456']], false))).toContain(`${visible('I\u202eD')} has numbers`)
})
it('what Excel makes otherwise is said once for each column, and of many names the first three', () => {
  const long = column('text', '', 'NOTE')
  const said = notedOf(clipOf([long], [['x'.repeat(32_768)], ['=1+1'], ['=2+2']], false))
  expect(said).toBe('NOTE has a text of more than 32,767 characters: Excel cuts it there. NOTE has text that begins like a formula: paste it with Ctrl+V, as “text only” would have Excel compute it.')
  expect(notedOf(clipOf([long], [['x'.repeat(32_767)], ['-'], ['-5'], ['a=b']], false))).toBeNull()
  const ids = (many: number) => clipOf(Array.from({ length: many }, (_, at) => column('number', 'int64', `ID${at + 1}`)), [Array.from({ length: many }, () => '1234567890123456')], false)
  expect(notedOf(ids(2))).toContain('ID1 and ID2 have numbers of more than 15 digits, which Excel would round: the columns arrive as text.')
  expect(notedOf(ids(3))).toContain('ID1, ID2 and ID3 have')
  expect(notedOf(ids(5))).toContain('ID1, ID2, ID3 and 2 more have')
})
