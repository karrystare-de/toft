// The rows that a run gave a page (`SampleRows`): their columns have DuckDB's names of types.
import { afterEach, expect, it } from 'vitest'
import { createApp, h, nextTick, type App } from 'vue'
import SampleRows from '../src/screens/pipelines/SampleRows.vue'

const box = document.createElement('div')
let app: App | undefined
afterEach(() => { app?.unmount(); box.remove() })
function show(types: Record<string, string>, cells: string[][]): void {
  const columns = Object.entries(types).map(([name, type]) => ({ name, type }))
  app = createApp({ render: () => h(SampleRows, { level: 'acme', label: 'Rows', columns, rows: { columns: Object.keys(types), rows: cells } }) })
  document.body.append(box)
  app.mount(box)
}
const NUMBERS = ['TINYINT', 'SMALLINT', 'INTEGER', 'BIGINT', 'HUGEINT', 'UTINYINT', 'USMALLINT', 'UINTEGER', 'UBIGINT', 'UHUGEINT', 'BIGNUM', 'DECIMAL(18,3)', 'FLOAT', 'DOUBLE']
const OTHERS = ['INTERVAL', 'INTEGER[]', 'DECIMAL(9,2)[3]', 'STRUCT(a INTEGER)', 'MAP(INTEGER, DOUBLE)', 'UNION(num INTEGER)', 'VARCHAR', 'BIT', 'POINT', 'DATE']

it.each([...NUMBERS.map((type) => [type, true] as const), ...OTHERS.map((type) => [type, false] as const)])('%s is a number: %s', (type, is) => {
  show({ a: type }, [['1']])
  expect(box.querySelectorAll('.grid-row .is-number')).toHaveLength(is ? 1 : 0)
})
it('lengths of time are not sorted as numbers, nor said to be', async () => {
  show({ took: 'INTERVAL' }, [['10 days, 0:00:00'], ['1 day, 0:00:00']])
  box.querySelector<HTMLElement>('.grid-head .grid-cell')?.click()
  await nextTick()
  expect(box.textContent).toContain('Sorted by took, A to Z')
})
