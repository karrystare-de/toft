// The grid of rows (`DataGrid`), by itself: what it reads of the rows it is given.
import { afterEach, expect, it } from 'vitest'
import { createApp, h, nextTick, shallowRef } from 'vue'
import DataGrid, { type GridCell } from '../src/components/DataGrid.vue'

const box = document.createElement('div')
afterEach(() => { box.remove() })

it('a batch of 5,000 rows is not read whole: a screenful, and at first some to measure by', async () => {
  let read = 0
  const row = (): GridCell[] => new Proxy<GridCell[]>(['1'], { get: (cells, at, self) => { if (at === '0') read += 1; return Reflect.get(cells, at, self) as unknown } })
  const many = (count: number) => Array.from({ length: count }, row)
  const rows = shallowRef(many(4000))
  const columns = [{ name: 'n', type: 'int64', kind: 'number' }]
  const app = createApp({ setup: () => () => h(DataGrid, { label: 'Rows', columns, rows: rows.value, whole: async () => '' }) })
  document.body.append(box)
  app.mount(box)
  await nextTick()
  expect(box.querySelectorAll('.grid-row').length).toBeGreaterThan(10)
  expect(read).toBeLessThan(400)
  read = 0
  rows.value = [...rows.value, ...many(1000)]
  await nextTick()
  expect(read).toBeLessThan(200)
  app.unmount()
})
