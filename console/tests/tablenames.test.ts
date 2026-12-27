// The tables of a profile that a SQL box offers (ticket 126), as each engine reads their names: `¦` is
// the cursor. The lakes' tables, and how a list is made of all that there is, are in names.test.ts.
import { describe, expect, it } from 'vitest'
import { type Known, namesAt, type Offered, type ProfileTable } from '../src/editor/names'
import { statementsOf } from '../src/editor/statements'
import { tokensOf } from '../src/editor/tokens'

let last = 0
const table = (schema: string | null, name: string, columns: ProfileTable['columns'] = null, more: Partial<ProfileTable> = {}): ProfileTable =>
  ({ number: (last += 1), schema, own: false, name, type: 'table', columns, ...more })
const own = { own: true }
const ORACLE: Known = {
  tables: [
    table(null, 'ORDERS', [['ORDER_ID', 'NUMBER(10)'], ['REGION', 'VARCHAR2(40 CHAR)'], ['Order Date', 'DATE']], own),
    table(null, 'ORDER_LINES', null, own), table(null, 'V_OPEN', [['ORDER_ID', 'NUMBER']], { ...own, type: 'view' }), table(null, 'Mixed Case', [['A', 'DATE']], own), table(null, 'LEVEL', [['B', 'DATE']], own),
    table('SALES', 'ORDERS', [['SALE_ID', 'NUMBER']]), table('SALES', 'CUSTOMERS'),
  ],
  binds: [], last: [],
}
const POSTGRES: Known = {
  tables: [
    table('public', 'orders', [['id', 'integer'], ['Region', 'text']], own), table('public', 'Orders', [['big', 'integer']], own), table('public', 'lines', null, own), table('sales', 'customers', [['id', 'integer']]),
  ],
  binds: [], last: [],
}
interface More { engine?: string; known?: Known; asked?: boolean }
function at(marked: string, { engine = 'oracle', known = engine === 'postgres' ? POSTGRES : ORACLE, asked = true }: More = {}): Offered | null {
  const [before = '', after = ''] = marked.split('¦')
  const sql = before + after
  const tokens = tokensOf(sql, engine)
  return namesAt({ sql, engine, tokens, statements: statementsOf(sql, engine, tokens) }, before.length, known, asked)
}
/** The statement as it is once each of what is offered was taken. */
function taken(marked: string, more: More = {}): string[] | null {
  const [sql, found] = [marked.replace('¦', ''), at(marked, more)]
  return found && found.offers.filter(({ kind }) => kind !== 'SQL word' && kind !== 'function').map(({ text, from }) => sql.slice(0, from ?? found.from) + text + sql.slice(found.to))
}
const texts = (marked: string, more: More = {}) => at(marked, more)?.offers.map(({ text }) => text) ?? null
const some = (marked: string, count: number, more: More = {}) => texts(marked, more)?.slice(0, count)

describe('where a table is wanted', () => {
  it('the login’s own tables are offered by their names alone, and the others with their schema', () => {
    expect(some('select * from ¦', 7)).toEqual(['ORDERS', 'ORDER_LINES', 'V_OPEN', '"Mixed Case"', '"LEVEL"', 'SALES.ORDERS', 'SALES.CUSTOMERS'])
    expect(some('select * from ¦', 4, { engine: 'postgres' })).toEqual(['orders', '"Orders"', 'lines', 'sales.customers'])
  })
  it('each says what it is', () => {
    expect(at('select * from ¦')?.offers.slice(0, 3).map(({ kind }) => kind)).toEqual(['table', 'table', 'view'])
  })
  it('one is found by what it is called, with its schema or without', () => {
    expect(texts('select * from cus¦')).toEqual(['SALES.CUSTOMERS'])
    expect(some('select * from ord¦', 3)).toEqual(['ORDERS', 'ORDER_LINES', 'SALES.ORDERS'])
    expect(some('select * from sales¦', 2)).toEqual(['SALES.ORDERS', 'SALES.CUSTOMERS'])
  })
  it('behind a schema are its tables', () => {
    expect(texts('select * from sales.¦')).toEqual(['ORDERS', 'CUSTOMERS'])
    expect(texts('select * from public.¦', { engine: 'postgres' })).toEqual(['orders', '"Orders"', 'lines'])
  })
  it('those that the text has already come first', () => {
    expect(some('select * from v_open v join ¦', 2)).toEqual(['V_OPEN', 'ORDERS'])
  })
})

describe('a dot', () => {
  const COLUMNS = ['ORDER_ID', 'REGION', '"Order Date"']
  it.each([
    ['an alias', 'select o.¦ from orders o'], ['the table', 'select orders.¦ from orders'], ['the table before its FROM is there', 'select orders.¦'], ['the table in quotes', 'select o.¦ from "ORDERS" o'],
    ['the second of two', 'select o.¦ from sales.customers c join orders o on 1 = 1'],
  ])('behind %s offers its columns', (_what, marked) => { expect(texts(marked)).toEqual(COLUMNS) })
  it('of a table with its schema offers that one’s, and not those of its own schema', () => {
    expect(texts('select o.¦ from sales.orders o')).toEqual(['SALE_ID'])
    expect(texts('select sales.orders.¦')).toEqual(['SALE_ID'])
  })
  it('offers no columns of a table that the server would not find by what is written', () => {
    expect(texts('select o.¦ from "orders" o')).toBeNull() // Oracle has ORDERS
    expect(texts('select o.¦ from "Orders" o', { engine: 'postgres' })).toEqual(['big'])
    expect(texts('select o.¦ from Orders o', { engine: 'postgres' })).toEqual(['id', '"Region"'])
    expect(texts('select o.¦ from customers o')).toBeNull() // it is of another schema
    expect(texts('select o.¦ from hr.sales.orders o')).toBeNull()
  })
  it('of SQLite is of the table in any case', () => {
    const known = { ...ORACLE, tables: [table('main', 'Orders', [['id', 'INTEGER']], own)] }
    for (const text of ['orders', 'ORDERS', '"orders"', 'main.orders']) expect(texts(`select o.¦ from ${text} o`, { engine: 'sqlite', known })).toEqual(['id'])
  })
  it('of an alias that names the columns itself offers none of the table’s', () => {
    expect(texts('select o.¦ from orders as o(a, b)')).toBeNull()
    expect(texts('select o.¦ from order_lines o(a, b)')).toBeNull() // and none is asked for
  })
  it('behind the name of a WITH offers nothing, whatever table is called so', () => {
    expect(texts('with orders as (select 1 as a from dual) select orders.¦ from orders')).toBeNull()
    expect(texts('with orders as (select 1 as a from dual) select orders.¦')).toBeNull()
  })
})

describe('of names that differ by their case alone', () => {
  const POSTGRES_CASE: Known = {
    tables: [
      table('public', 'Orders', [['Id', 'integer'], ['ID', 'integer'], ['id', 'integer']], own), table('public', 'ORDERS', [['x', 'integer']], own), table('public', 'orders', [['y', 'integer']], own),
      table('Sales', 'leads', [['upper', 'integer']]), table('sales', 'leads', [['lower', 'integer']]), table('Stock', 'parts', [['no', 'integer']]), table('STOCK', 'Parts', [['no', 'integer']]),
    ],
    binds: [], last: [],
  }
  const ORACLE_CASE: Known = { tables: [table(null, 'ORDERS', [['ID', 'NUMBER'], ['Id', 'NUMBER']], own), table(null, 'Orders', [['a', 'NUMBER']], own), table(null, 'orders', [['b', 'NUMBER']], own), table('Hr', 'STAFF', [['NO', 'NUMBER']])], binds: [], last: [] }
  const pg = { engine: 'postgres', known: POSTGRES_CASE }
  const oracle = { known: ORACLE_CASE }
  it('each is offered, with the quotes that it needs', () => {
    expect(some('select * from ¦', 5, pg)).toEqual(['"Orders"', '"ORDERS"', 'orders', '"Sales".leads', 'sales.leads'])
    expect(some('select * from ¦', 3, oracle)).toEqual(['ORDERS', '"Orders"', '"orders"'])
    expect(texts('select o.¦ from "Orders" o', pg)).toEqual(['"Id"', '"ID"', 'id'])
    expect(texts('select o.¦ from orders o', oracle)).toEqual(['ID', '"Id"'])
  })
  it('and once, when the text has it in another way that is read the same', () => {
    expect(texts('select ORDERS.y from ord¦', pg)?.filter((text) => /^"?orders"?$/i.test(text))).toEqual(['"Orders"', '"ORDERS"', 'orders'])
  })
  it('what stands before a dot is read as the engine reads it: each schema has its own tables', () => {
    expect([texts('select * from Sales.¦', pg), texts('select * from "Sales".¦', pg)]).toEqual([['leads'], ['leads']])
    expect([texts('select l.¦ from Sales.leads l', pg), texts('select l.¦ from "Sales".leads l', pg)]).toEqual([['lower'], ['upper']])
    expect([texts('select sales.leads.¦', pg), texts('select "Sales".leads.¦', pg)]).toEqual([['lower'], ['upper']])
    expect(at('select * from "SALES".¦', pg)).toMatchObject({ offers: [{ text: '"Sales".leads' }, { text: 'sales.leads' }] })
  })
  it('a schema that would not be found as it is written is written anew with its table', () => {
    expect(taken('select * from stock.¦', pg)).toEqual(['select * from "Stock".parts', 'select * from "STOCK"."Parts"'])
    expect(taken('select * from Stock.par¦ p', pg)).toEqual(['select * from "Stock".parts p', 'select * from "STOCK"."Parts" p'])
    expect(taken('select * from hr.¦', oracle)).toEqual(['select * from "Hr".STAFF'])
    expect(taken('select * from "Hr".¦', oracle)).toEqual(['select * from "Hr".STAFF'])
    expect(at('select * from hr.¦', oracle)?.offers[0]?.name).toBe('"Hr".STAFF') // it says what it writes
  })
  it('an alias too is read as the engine reads it', () => {
    expect(texts('select O.¦ from orders o', pg)).toEqual(['y'])
    expect(texts('select "O".¦ from orders o', pg)).toBeNull()
    expect(texts('select "O".¦ from orders o', oracle)).toEqual(['ID', '"Id"'])
    expect(texts('with "Orders" as (select 1 as z) select o.¦ from orders o', pg)).toEqual(['y'])
    expect(texts('with orders as (select 1 as z) select o.¦ from "Orders" o', pg)).toEqual(['"Id"', '"ID"', 'id'])
  })
  it('a USING has the columns that both tables have, by the names that they have', () => {
    const known = { tables: [table('public', 'a', [['id', 'integer'], ['Id', 'integer'], ['no', 'integer']], own), table('public', 'b', [['ID', 'integer'], ['no', 'integer']], own)], binds: [], last: [] }
    expect(texts('select 1 from a join b using (¦)', { engine: 'postgres', known })?.slice(0, 2)).toEqual(['no', expect.not.stringMatching(/^"?id"?$/i)])
  })
  it('of an engine that looks at no case, what stands before a dot is found in any', () => {
    const known = { tables: [table('Main', 'orders', [['id', 'INTEGER']])], binds: [], last: [] }
    for (const text of ['main', 'MAIN', '"mAin"']) expect(taken(`select * from ${text}.¦`, { engine: 'sqlite', known })).toEqual([`select * from ${text}.orders`])
  })
})

describe('the login’s own schema on Oracle, whose name nobody keeps', () => {
  it('is the one that is written and not known: its columns and tables are offered', () => {
    expect(texts('select o.¦ from toft_reader.orders o')).toEqual(['ORDER_ID', 'REGION', '"Order Date"'])
    expect(texts('select toft_reader.orders.¦')).toEqual(['ORDER_ID', 'REGION', '"Order Date"'])
    expect(at('select l.¦ from toft_reader.order_lines l')).toMatchObject({ offers: [], wants: ORACLE.tables[1] })
    expect(texts('select * from toft_reader.¦')).toEqual(['ORDERS', 'ORDER_LINES', 'V_OPEN', '"Mixed Case"', '"LEVEL"'])
  })
  it('and no other: not one that is known, nor what may be an alias, nor on another engine', () => {
    expect(texts('select c.¦ from sales.order_lines c')).toBeNull()
    expect(texts('select toft_reader.¦')).toBeNull()
    expect(texts('select * from hr.¦', { engine: 'postgres' })).toBeNull()
    expect(texts('select o.¦ from hr.orders o', { engine: 'postgres' })).toBeNull()
  })
})

describe('where no names are there to offer', () => {
  const none = 'The names of erp are not loaded. Alt+K loads them'
  const known = { tables: [], binds: [], last: [], none }
  it.each([
    ['behind an alias', 'select o.¦ from orders o'], ['behind a table', 'select orders.¦ from orders'], ['behind a schema', 'select * from sales.¦'], ['before its FROM is there', 'select o.¦'], ['as letters follow', 'select o.id¦ from orders o'],
  ])('it is said %s to who asks', (_what, marked) => {
    expect(at(marked, { known })).toMatchObject({ offers: [], says: none })
    expect(at(marked, { known, asked: false })).toBeNull()
  })
  it.each([
    ['a WITH', 'with r as (select 1 as a from dual) select r.¦ from r'], ['the alias of a WITH', 'with r as (select 1 as a from dual) select x.¦ from r x'], ['a sub-select', 'select s.¦ from (select 1 as a from dual) s'], ['an alias with names of its own', 'select o.¦ from orders o(a, b)'],
  ])('not behind %s: a load would not help', (_what, marked) => {
    expect(at(marked, { known })).toBeNull()
  })
})

describe('columns that nobody has read', () => {
  const lines = ORACLE.tables[1]
  it.each([
    ['at the first dot', 'select l.¦ from order_lines l', false], ['with Ctrl+Space', 'select l.¦ from order_lines l', true], ['behind the table', 'select order_lines.¦ from order_lines', false],
    ['as letters follow', 'select l.id¦ from order_lines l', false],
  ])('are asked for %s', (_what, marked, asked) => {
    expect(at(marked, { asked })).toMatchObject({ offers: [], wants: lines })
  })
  it('are asked for behind a schema and a table too', () => {
    expect(at('select 1 from sales.customers.¦')).toMatchObject({ offers: [], wants: ORACLE.tables[6] })
  })
  it('and nowhere else: a table that is named, or a column without a dot, asks for nothing', () => {
    for (const marked of ['select * from order_lines¦', 'select ¦ from order_lines', 'select id¦ from order_lines l', 'select * from ¦', 'select * from sales.¦']) expect(at(marked)?.wants, marked).toBeUndefined()
  })
  it('make a column that another table has be offered with that one’s name: it may be theirs too', () => {
    expect(some('select ¦ from orders o join order_lines l on 1 = 1', 3)).toEqual(['o.ORDER_ID', 'o.REGION', 'o."Order Date"'])
    expect(some('select ¦ from orders o', 1)).toEqual(['ORDER_ID'])
  })
})

it('with 20,000 tables it answers as fast as with none, a letter after the other', () => {
  const tables = Array.from({ length: 20_000 }, (_, no) => table(no < 15_000 ? null : `SCHEMA_${no % 40}`, `TABLE_${no}_OF_ACCOUNTS`, no < 200 ? Array.from({ length: 40 }, (_, i) => [`COLUMN_${i}`, 'NUMBER'] as const) : null, { own: no < 15_000 }))
  const known = { ...ORACLE, tables }
  for (const marked of ['select * from ta¦', 'select * from accounts¦', 'select co¦ from table_7_of_accounts', 'select t.¦ from table_7_of_accounts t', 'select * from schema_7.¦']) {
    at(marked, { known }) // the first has more to do: once for each list
    const took = Array.from({ length: 5 }, () => {
      const began = performance.now()
      expect(at(marked, { known })?.offers.length, marked).toBeGreaterThan(10)
      return performance.now() - began
    })
    expect(Math.min(...took), marked).toBeLessThan(60)
  }
})
