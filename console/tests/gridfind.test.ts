// Finding in a grid's rows (`gridfind.ts`).
import { expect, it, vi } from 'vitest'
import type { GridCell } from '../src/components/DataGrid.vue'
import { folded, hasCut, hitsIn, isHit, make, wordsOf } from '../src/gridfind'

const rows: GridCell[][] = [
  ['Nguyễn Văn Đức', '1000.50', null],
  ['MÜLLER & Söhne', '1000', 'null'],
  ['Van Duc, Nguyen', '-5', { cut: 'a long note', size: 900 }],
  ['', '9007199254740993', 'two\nlines'],
]
const found = (typed: string, order: Uint32Array | null = null) => hitsIn(rows, order, 3, wordsOf(typed)).map((at) => [Math.floor(at / 3), at % 3])

it('finds words in any case and order, without their accents, and đ as d', () => {
  expect(found('duc nguyen')).toEqual([[0, 0], [2, 0]])
  expect(found('ĐỨC')).toEqual([[0, 0], [2, 0]])
  expect(found('muller')).toEqual([[1, 0]])
  expect(found('Müller  sohne')).toEqual([[1, 0]])
  expect(folded('ĐẶNG Ünal İ')).toBe('dang unal i')
})
it('each word must be in the same cell', () => {
  expect(found('nguyen 1000')).toEqual([])
})
it('a number is found by its digits, as they are', () => {
  expect(found('1000')).toEqual([[0, 1], [1, 1]])
  expect(found('4740993')).toEqual([[3, 1]])
})
it('a null is no text `null`, and a cut text is found only as far as it is here', () => {
  expect(found('null')).toEqual([[1, 2]])
  expect(found('long note')).toEqual([[2, 2]])
  expect(hasCut(rows)).toBe(true)
  expect(hasCut(rows.slice(0, 2))).toBe(false)
})
it('nothing typed finds nothing', () => {
  expect(found('')).toEqual([])
  expect(found('   ')).toEqual([])
  expect(isHit(rows[0] ?? [], 0, [])).toBe(false)
})
it('the hits come in the order the rows show in', () => {
  expect(found('nguyen', Uint32Array.from([3, 2, 1, 0]))).toEqual([[1, 0], [3, 0]])
})
it('many rows are read in parts, with the page between them, and a stop ends it', () => {
  vi.useFakeTimers()
  const read: number[] = []
  const many = Array.from({ length: 1200 }, (_, at) => new Proxy<GridCell[]>(['x'], { get: (cells, key, self) => { if (key === '0') read.push(at); return Reflect.get(cells, key, self) as unknown } }))
  const done = vi.fn()
  make(many, done)
  expect(new Set(read).size).toBe(500)
  vi.runAllTimers()
  expect(new Set(read).size).toBe(1200)
  expect(done).toHaveBeenCalledOnce()
  const others = many.map((row) => [...row])
  const never = vi.fn()
  make(others, never)()
  vi.runAllTimers()
  expect(never).not.toHaveBeenCalled()
  vi.useRealTimers()
})
