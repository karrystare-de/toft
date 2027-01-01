// Which names a SQL box offers at a place of its text (`names.ts`): `¦` is the cursor. When the list
// opens, and what its keys do, is in offers.test.ts.
import { describe, expect, it } from 'vitest'
import { type Known, namesAt, type Offered } from '../src/editor/names'
import { nameIn, wordsFor, WORDS } from '../src/editor/sqlwords'
import { statementsOf } from '../src/editor/statements'
import { tokensOf } from '../src/editor/tokens'

const LAKES: Known = {
  tables: [
    { lake: 'sales', name: 'customers', columns: [['customer_id', 'BIGINT'], ['name', 'VARCHAR'], ['Tên khách', 'VARCHAR'], ['order', 'VARCHAR']] },
    { lake: 'sales', name: 'orders', columns: [['order_id', 'BIGINT'], ['customer_id', 'BIGINT'], ['amount', 'DECIMAL(18,2)'], ['ordered_at', 'TIMESTAMP']] },
    { lake: 'my-lake', name: '2026', columns: [['day', 'DATE']] },
  ],
  binds: [], last: [],
}
function at(marked: string, { engine = 'duckdb', known = LAKES, asked = true }: { engine?: string; known?: Known; asked?: boolean } = {}): Offered | null {
  const [before = '', after = ''] = marked.split('¦')
  const sql = before + after
  const tokens = tokensOf(sql, engine)
  return namesAt({ sql, engine, tokens, statements: statementsOf(sql, engine, tokens) }, before.length, known, asked)
}
const names = (...given: Parameters<typeof at>) => at(...given)?.offers.map(({ name }) => name) ?? null
const some = (marked: string, more: Parameters<typeof at>[1] = {}, count = 4) => names(marked, more)?.slice(0, count) ?? null
/** What the text is once the first of `kind`, or the first of all, is taken. */
function taken(marked: string, name?: string, more: Parameters<typeof at>[1] = {}): string {
  const found = at(marked, more)
  const offer = found?.offers.find((one) => !name || one.name === name)
  if (!found || !offer) throw new Error(`no ${name ?? 'name'} at ${marked}`)
  const sql = marked.replace('¦', '')
  return `${sql.slice(0, found.from)}${offer.text}¦${sql.slice(found.to)}`
}
const PROFILE: Known = { tables: [], binds: [], last: [] }

describe('a dot', () => {
  const COLUMNS = ['order_id', 'customer_id', 'amount', 'ordered_at']
  it.each([
    ['after an alias', 'select o.¦ from sales.orders o'], ['with AS', 'select o.¦ from sales.orders as o'], ['the FROM after the cursor on its own line', 'select o.¦\nfrom sales.orders o\nwhere 1 = 1'],
    ['the FROM before it', 'from sales.orders o select o.¦'], ['after the table', 'select orders.¦ from sales.orders'], ['after its lake and its name', 'select sales.orders.¦ from sales.orders'],
    ['an alias in capitals', 'select O.¦ from sales.orders o'], ['an alias in quotes', 'select "o".¦ from sales.orders "O"'], ['a table in quotes', 'select o.¦ from "sales"."Orders" o'],
    ['in WHERE', 'select 1 from sales.orders o where o.¦'], ['in ON', 'select 1 from sales.customers c join sales.orders o on o.¦ = c.customer_id'], ['the second of several', 'select o.¦ from sales.customers c, sales.orders o'],
    ['a sub-select’s own', 'select * from sales.customers o where exists (select 1 from sales.orders o where o.¦)'], ['from within a sub-select', 'select * from sales.orders o where exists (select 1 from sales.customers c where o.¦)'],
    ['the first of a UNION', 'select o.¦ from sales.orders o union all select o.name from sales.customers o'], ['the second of one', 'select o.name from sales.customers o union all select o.¦ from sales.orders o'],
    ['in a function', 'select sum(o.¦) from sales.orders o'], ['behind one with FROM in it', 'select extract(year from o.ordered_at), o.¦ from sales.orders o'], ['in the statement of the cursor', 'select o.name from sales.customers o; select o.¦ from sales.orders o; select 1'],
    ['in a WITH’s own text', 'with a as (select o.¦ from sales.orders o) select * from a'], ['behind IS DISTINCT FROM', 'select 1 from sales.orders o where o.amount is distinct from o.¦'], ['with comments between', 'select o.¦ from /* the */ sales.orders -- all\n o'],
    ['a sub-select in the first of a UNION', 'select (select o.¦) from sales.orders o union select 1 from sales.customers o'], ['a sub-select in FROM, of a table before it', 'select 1 from sales.orders o, (select o.¦) x'],
    ['a LATERAL', 'select o.¦ from lateral sales.orders o'], ['in ORDER BY', 'select 1 from sales.orders o order by o.¦ desc'],
  ])('%s offers its columns', (_what, marked) => { expect(names(marked)).toEqual(COLUMNS) })
  it('narrows them by what is typed behind it, with each one’s type', () => {
    expect(at('select o.or¦ from sales.orders o')?.offers).toEqual([{ name: 'order_id', text: 'order_id', kind: 'BIGINT' }, { name: 'ordered_at', text: 'ordered_at', kind: 'TIMESTAMP' }])
    expect(names('select o.id¦ from sales.orders o')).toEqual(['order_id', 'customer_id'])
  })
  it.each([
    ['a lake', 'select * from sales.¦', ['customers', 'orders']], ['a lake whose name an alias has too', 'select * from sales.orders sales, sales.¦', ['orders', 'customers']], ['a lake in quotes', 'select * from "my-lake".¦', ['2026']],
    ['a lake, narrowed', 'select * from sales.ord¦', ['orders']], ['a lake after JOIN', 'select * from sales.orders o join sales.¦', ['orders', 'customers']], ['a lake in capitals', 'select * from SALES.¦', ['customers', 'orders']],
    ['before WHERE on the next line', 'select * from sales.¦\nwhere 1 = 1', ['customers', 'orders']],
  ])('after %s offers its tables', (_what, marked, tables) => { expect(names(marked)).toEqual(tables) })
  it.each([
    ['a WITH of the text', 'with o as (select 1 as a) select o.¦ from o'], ['a WITH that is called as a lake', 'with sales as (select 1 as a) select sales.¦ from sales'], ['a sub-select', 'select o.¦ from (select 1 as a) o'],
    ['a table that is not known', 'select o.¦ from sales.gone o'], ['an alias of nothing', 'select x.¦ from sales.orders o'], ['a function’s rows', 'select r.¦ from range(10) r'], ['an alias with columns of its own', 'select o.¦ from sales.orders o(a, b)'],
    ['a table behind the sub-select in FROM', 'select 1 from (select o.¦ from range(5)) x, sales.orders o'], ['a table behind the ON', 'select 1 from sales.customers c join range(5) r on o.¦ join sales.orders o on true'],
    ['a table of the statement in the text of its WITH', 'with a as (select 1 from range(5) where o.¦) select 1 from sales.orders o'], ['a number', 'select 1.¦'], ['a bracket', 'select (a).¦'], ['a lake, a table and a column', 'select sales.orders.amount.¦ from sales.orders'],
  ])('after %s offers nothing, as it is not known', (_what, marked) => { expect(names(marked)).toBeNull() })
  it('after an older version offers what the table has today, and says so', () => {
    const found = at('select o.¦ from sales."orders@3" o')
    expect([found?.offers.map(({ name }) => name), found?.says]).toEqual([COLUMNS, 'As sales.orders is now: version 3 may have others'])
    expect(names('select "orders@3".¦ from sales."orders@3"')).toEqual(COLUMNS)
    expect(at('select o.¦ from sales.orders o')?.says).toBeUndefined()
  })
})

describe('a lake whose name is written with marks of their own, as macOS writes one', () => {
  const known: Known = { tables: [{ lake: 'sales', name: 'Kết quả'.normalize('NFD'), columns: [] }, { lake: 'Bán hàng'.normalize('NFD'), name: 'orders', columns: [] }], binds: [], last: [] }
  it.each([['k', 'its first letter'], ['ket', 'its first word'], ['kết', 'the same with marks'], ['qu', 'its second word']])('has its table found by “%s”, %s', (typed) => {
    expect(names(`select * from ${typed}¦`, { known })).toContain(`sales.${'Kết quả'.normalize('NFD')}`)
  })
  it('and a table in it by its own first letter', () => {
    expect(names('select * from o¦', { known })?.[0]).toBe(`${'Bán hàng'.normalize('NFD')}.orders`)
  })
})

describe('without a dot', () => {
  it('after FROM and JOIN come the tables, then the names of the text', () => {
    for (const marked of ['select * from ¦', 'select 1 where 1 in (select 1 from ¦)']) expect(some(marked, {}, 3), marked).toEqual(['sales.customers', 'sales.orders', 'my-lake.2026'])
    for (const marked of ['select * from sales.orders o join ¦', 'select * from sales.orders o, ¦']) expect(some(marked, {}, 3), marked).toEqual(['sales.orders', 'sales.customers', 'my-lake.2026'])
    expect(names('with recent as (select 1) select * from re¦')?.[0]).toBe('recent')
    expect(names('select * from ord¦')).toEqual(['sales.orders', 'order by', 'order by all'])
  })
  it('elsewhere the columns of the statement’s tables come first, the nearest table’s before the others’', () => {
    expect(some('select ¦ from sales.orders o', {}, 5)).toEqual(['order_id', 'customer_id', 'amount', 'ordered_at', 'sales'])
    expect(some('select 1 from sales.orders o where exists (select 1 from sales.customers c where ¦)', {}, 5)).toEqual(['c.customer_id', 'name', 'Tên khách', 'order', 'order_id'])
    expect(some('select cu¦ from sales.orders o', {}, 2)).toEqual(['customer_id', 'current row'])
  })
  it('a column that two of its tables have is offered with each table’s name before it', () => {
    const both = 'from sales.orders o join sales.customers on true'
    expect(names(`select cust¦ ${both}`)?.slice(0, 2)).toEqual(['o.customer_id', 'customers.customer_id'])
    expect(taken(`select CUST¦ ${both}`, 'customers.customer_id')).toBe(`select customers.customer_id¦ ${both}`)
    expect(names(`select 1 ${both} where cu¦`)?.slice(0, 2)).toEqual(['o.customer_id', 'customers.customer_id'])
    expect(names('select cust¦ from sales.orders "My o", sales.orders')?.slice(0, 2)).toEqual(['"My o".customer_id', 'orders.customer_id'])
    const crm = { ...LAKES, tables: [...LAKES.tables, { lake: 'crm', name: 'orders', columns: [['order_id', 'BIGINT']] as const }] }
    expect(names('select order_i¦ from sales.orders, crm.orders', { known: crm })).toEqual(['sales.orders.order_id', 'crm.orders.order_id'])
    const using = at('select 1 from sales.orders o join sales.customers c using (¦)')?.offers.filter(({ kind }) => !/word|function|text|table/.test(kind))
    expect(using?.map(({ text }) => text)).toEqual(['customer_id']) // what the two of them have, without a name before it
  })
  it('behind DISTINCT are columns, but for IS DISTINCT FROM', () => {
    expect(some('select distinct ¦ from sales.orders')).toEqual(['order_id', 'customer_id', 'amount', 'ordered_at'])
    expect(some('select 1 from sales.orders where amount is not distinct from ¦')).toEqual(['order_id', 'customer_id', 'amount', 'ordered_at'])
  })
  it('the tables that the text names already come before the others', () => {
    const known = { ...LAKES, tables: ['crm', 'group', 'sales'].map((lake) => ({ lake, name: 'orders', columns: [] })) }
    expect(some('select * from ord¦', { known }, 3)).toEqual(['crm.orders', 'group.orders', 'sales.orders'])
    expect(some('select 1 from sales.orders;\nselect * from ord¦', { known }, 3)).toEqual(['sales.orders', 'crm.orders', 'group.orders'])
    expect(some('select 1 from "group"."orders";\nselect * from ord¦', { known }, 3)).toEqual(['group.orders', 'crm.orders', 'sales.orders'])
  })
  it('at the start of a statement there are the words alone', () => {
    expect(names('se¦')).toEqual(['select'])
    expect(names('select 1 from sales.orders;\nse¦')).toEqual(['select'])
    expect(some('¦', {}, 3)).toEqual(['select', 'from', 'where'])
  })
  it('the names of the text are offered once, but for its words, its aliases of one letter and what is being typed', () => {
    const found = at("select region_code, Region_Code from shops s where region_code = 'reg_ion' and reg¦ -- regent", { engine: 'oracle', known: PROFILE })
    expect(found?.offers.filter(({ kind }) => kind === 'in the text')).toEqual([{ name: 'region_code', text: 'region_code', kind: 'in the text' }])
    expect(names('select "Order Date", s.shop from shops s where da¦', { engine: 'postgres', known: PROFILE })).toEqual(['date', 'date_trunc', 'date_part', '"Order Date"'])
  })
  it('a name that begins so comes before one that has it inside, and one that is typed out before all', () => {
    expect(names('select customer_id, idle, id from t where id¦', { engine: 'sqlite', known: PROFILE })).toEqual(['id', 'idle', 'customer_id'])
    expect(names('select 1 from sales.orders where or¦')?.[0]).toBe('or')
  })
  it('one letter finds only what begins with it', () => {
    expect(names('select a¦ from sales.orders o')).toContain('amount')
    expect(names('select a¦ from sales.orders o')).not.toContain('sales.customers')
  })
  it('a word of SQL is found by the start of its words, and by nothing inside them', () => {
    expect(names('select 1 from t where jo¦', { engine: 'sqlite', known: PROFILE })).toEqual(['join', 'left join', 'inner join', 'right join', 'full join', 'cross join'])
    expect(names('select 1 from t where nt¦', { engine: 'sqlite', known: PROFILE })).toEqual(['ntile'])
  })
})

describe('words that go together', () => {
  it.each(['', ...Object.keys(WORDS)])('are offered on, and none is written twice: %s', (engine) => {
    const { words } = wordsFor(engine)
    for (const phrase of words.filter((word) => word.includes(' '))) {
      for (const said of [phrase, phrase.toUpperCase()]) {
        for (let end = 1; end <= phrase.length; end += 1) {
          const before = 'select 1 from t o '
          const now = `${before}${said.slice(0, end)}`
          for (const asked of [true, false]) {
            const found = at(`${now}¦`, { engine, known: PROFILE, asked })
            for (const { text } of found?.offers ?? []) {
              const written = `${now.slice(0, found?.from)}${text}`.slice(before.length).toLowerCase()
              expect(written, now).not.toMatch(/\b(\w+) \1\b/)
              if (end === phrase.length && text.includes(' ')) expect(words, now).toContain(written)
            }
          }
        }
        expect(names(`select 1 from t o ${said}¦`, { engine, known: PROFILE, asked: false }), said).toBeNull()
      }
    }
  })
  it('go on behind those that stand there, over a line end too', () => {
    expect(names('select 1 from t order b¦')?.slice(0, 2)).toEqual(['by', 'by all'])
    expect(names('SELECT 1 FROM t ORDER\nBY¦')).toEqual(['BY', 'BY ALL'])
    expect(names('select 1 from t o left jo¦')).toEqual(['join'])
    expect(names('select 1 from t where a is not nu¦')?.slice(0, 1)).toEqual(['null'])
    expect(names('select 1 from t o left /* one */ jo¦')).toEqual(['join'])
    expect(names('select o.left jo¦ from t o')).toEqual(['join', 'left join', 'inner join', 'right join', 'full join', 'cross join', 'asof join'])
  })
  it('and no name is offered that stands right before', () => {
    expect(names('select amount amou¦ from sales.orders')).toBeNull()
    expect(names('select case when a then case when b then 1 end en¦ from t')).toEqual(['end']) // of two CASEs
  })
})

describe('what is typed is matched', () => {
  it.each([['TEN', 'select TEN¦ from sales.customers'], ['tên', 'select tên¦ from sales.customers'], ['ten', 'select ten¦ from sales.customers']])('without marks and in any case: %s', (_typed, marked) => {
    expect(names(marked)).toContain('Tên khách')
  })
  it('and a name keeps its case and its marks, in quotes where it needs them', () => {
    expect(taken('select ten¦ from sales.customers')).toBe('select "Tên khách"¦ from sales.customers')
    expect(taken('select ORDER_I¦ from sales.orders')).toBe('select order_id¦ from sales.orders')
    expect(taken('select ord¦ from sales.customers', 'order')).toBe('select "order"¦ from sales.customers')
    expect(taken('select c.ord¦ from sales.customers c', 'order')).toBe('select c.order¦ from sales.customers c') // after a dot DuckDB takes every word
    expect(taken('select * from my¦')).toBe('select * from "my-lake"."2026"¦')
    expect(taken('select * from "my-lake".¦')).toBe('select * from "my-lake"."2026"¦')
  })
  it('words of SQL are small or capital as what is typed is, or else as the word before', () => {
    expect([taken('sel¦'), taken('SEL¦'), taken('Sel¦')]).toEqual(['select¦', 'SELECT¦', 'select¦'])
    expect([taken('SELECT 1 FROM t ORD¦'), taken('select 1 from T ord¦')]).toEqual(['SELECT 1 FROM t ORDER BY¦', 'select 1 from T order by¦'])
    expect([names('SELECT 1 FROM T WHERE 1 = 1 ¦', { engine: 'oracle', known: PROFILE })?.[0], names('select 1 from T where 1 = 1 ¦', { engine: 'oracle', known: PROFILE })?.[0]]).toEqual(['SELECT', 'select'])
  })
})

describe('nothing is offered', () => {
  it.each([
    ['in a text', "select 'sel¦'"], ['in one that has no end', "select 'sel¦"], ['in a comment', 'select 1 -- sel¦'], ['in a block of one', 'select /* sel¦ */ 1'], ['in one that has no end', 'select /* sel¦'],
    ['in a name in quotes', 'select "ord¦" from sales.orders'], ['in one that has no end', 'select * from sales."ord¦'], ['right behind one', 'select "order_id"¦ from sales.orders'], ['right behind a text', "select 'a'¦"],
    ['in a number', 'select 12¦'], ['in one with letters', 'select 1e¦'], ['nor in a hexadecimal one', 'select 0xse¦'], ['after a cast', 'select a::da¦'], ['after a sign that belongs to a name', 'select a@se¦'],
  ])('%s', (_what, marked) => {
    expect(names(marked)).toBeNull()
    expect(names(marked, { asked: false })).toBeNull()
  })
  it.each([
    ['for one letter', 'select o¦ from sales.orders'], ['for none', 'select ¦ from sales.orders'], ['in the middle of a word', 'select or¦der_i from sales.orders'], ['before a word, after a dot', 'select o.¦id from sales.orders o'], ['for a word that is typed out', 'select¦'],
  ])('unless it is asked for: %s', (_what, marked) => {
    expect(names(marked, { asked: false })).toBeNull()
    expect(names(marked)).not.toBeNull()
  })
  it('for a word of its engine that is typed out, unless a name begins so', () => {
    for (const word of ['as', 'by', 'on', 'in', 'is', 'group', 'order', 'left', 'max', 'date']) expect(names(`select 1 from t where ${word}¦`, { asked: false, known: PROFILE }), word).toBeNull()
    expect(names('select 1 from sales.orders where or¦', { asked: false })).toEqual(['or', 'order_id', 'ordered_at', 'orders', 'order by', 'order by all', 'sales.orders'])
    expect(names('select 1 from t where in¦')).not.toBeNull()
    expect(names('select 1 from t where max¦')).toEqual(['max'])
  })
  it('for a word that nothing holds', () => { expect(names('select xyzzy¦')).toBeNull() })
  it('of another engine', () => {
    const has = (engine: string, word: string) => names(`select 1 from t where ${word.slice(0, 3)}¦`, { engine, known: PROFILE })?.includes(word) ?? false
    const all: [string, string[]][] = [['nvl', ['oracle']], ['sysdate', ['oracle']], ['limit', ['postgres', 'sqlite', 'duckdb']], ['qualify', ['duckdb']], ['ilike', ['postgres', 'duckdb']], ['julianday', ['sqlite']], ['coalesce', ['oracle', 'postgres', 'sqlite', 'duckdb']]]
    for (const [word, engines] of all) expect(Object.keys(WORDS).filter((engine) => has(engine, word)), word).toEqual(engines)
  })
})

describe('a name in the middle of which the cursor stands', () => {
  it('is replaced as a whole', () => {
    expect(taken('select or¦der_x from sales.orders', 'order_id')).toBe('select order_id¦ from sales.orders')
    expect(taken('select ¦amount from sales.orders', 'order_id')).toBe('select order_id¦amount from sales.orders') // nothing of it is typed
  })
})

describe('the values that are named', () => {
  const known: Known = { ...PROFILE, binds: ['since', 'region'] }
  it('are offered after a `:`, those of the text and of the page’s fields, each once', () => {
    expect(names('select 1 from t where day >= :day and shop = :¦', { engine: 'oracle', known })).toEqual([':day', ':since', ':region'])
    expect(names('select 1 from t where day >= :day and shop = :¦', { engine: 'sqlite', known, asked: false })).toEqual([':day', ':since', ':region'])
    expect(taken('select 1 from t where a = :r¦', ':region', { engine: 'oracle', known })).toBe('select 1 from t where a = :region¦')
  })
  it('but never the one that is being typed', () => {
    expect(names('select 1 from t where a = :day and b = :da¦', { engine: 'oracle' })).toEqual([':day'])
    expect(names('select 1 from t where a = :day and b = :day¦', { engine: 'sqlite', asked: false })).toBeNull()
    expect(names('select 1 from t where b = :da¦', { engine: 'sqlite' })).toBeNull()
    expect(names('select 1 from t where a = %(day)s and b = %(da¦)s', { engine: 'postgres' })).toEqual(['%(day)s'])
    expect(names('select 1 from t where b = :da¦', { engine: 'oracle', known: { ...PROFILE, binds: ['da', 'day'] } })).toEqual([':day'])
  })
  it('and without one with it, but for a value', () => {
    expect(at('select 1 from t where a = reg¦', { engine: 'oracle', known })?.offers[0]).toEqual({ name: ':region', text: ':region', kind: 'value' })
  })
  it('as PostgreSQL has them', () => {
    expect(taken('select 1 from t where a = %(r¦)', '%(region)s', { engine: 'postgres', known })).toBe('select 1 from t where a = %(region)s¦')
    expect(taken('select 1 from t where a = %(¦', '%(region)s', { engine: 'postgres', known })).toBe('select 1 from t where a = %(region)s¦')
    expect(taken('select 1 from t where a = reg¦', '%(region)s', { engine: 'postgres', known })).toBe('select 1 from t where a = %(region)s¦')
  })
  it('as DuckDB has them over the lakes, where a `:` is of a struct or a list', () => {
    const over = { known: { ...LAKES, binds: ['region'] } }
    expect(names('select {a:re¦}', over)).toBeNull()
    expect(names('select 1 from sales.orders where day >= $day and shop = $¦', over)).toEqual(['$day', '$region'])
    expect(names('select 1 from sales.orders where day >= $day and shop = $¦', { ...over, asked: false })).toEqual(['$day', '$region'])
    expect(taken('select 1 from sales.orders where a = $r¦', '$region', over)).toBe('select 1 from sales.orders where a = $region¦')
    expect(at('select 1 from sales.orders where a = reg¦', over)?.offers).toContainEqual({ name: '$region', text: '$region', kind: 'value' })
    expect(names('select $$ $day $$, {a:day}, $1 from sales.orders where a = $¦')).toBeNull() // a text, a struct, a place
  })
})

it('the last result’s columns are offered as its engine writes them, and none that is no name', () => {
  const last = [['ORDER_ID', 'NUMBER'], ['order date', 'DATE'], ['COUNT(*)', 'NUMBER'], ['DATE', 'DATE'], ['?column?', 'text']] as const
  const offered = (engine: string) => at('select 1 from t where ¦', { engine, known: { ...PROFILE, last } })?.offers.filter(({ kind }) => kind === 'last result').map(({ text }) => text)
  expect(offered('oracle')).toEqual(['ORDER_ID', '"order date"', '"DATE"'])
  expect(offered('postgres')).toEqual(['"ORDER_ID"', '"order date"', '"DATE"'])
  expect(offered('duckdb')).toEqual(['ORDER_ID', '"order date"', 'DATE'])
})
it('a name is written in quotes only where it needs them', () => {
  expect([nameIn('a"b', 'sqlite'), nameIn('Order', 'sqlite'), nameIn('Region', 'sqlite'), nameIn('Region', 'postgres'), nameIn('region', 'postgres'), nameIn('1a', 'duckdb')]).toEqual(['"a""b"', '"Order"', 'Region', '"Region"', 'region', '"1a"'])
})
it('no engine’s words are said twice', () => {
  for (const engine of ['', ...Object.keys(WORDS)]) {
    const { words, functions } = wordsFor(engine)
    expect(words.filter((word, i) => words.indexOf(word) !== i || !/^[a-z]+(?: [a-z]+)*$|_/.test(word)), engine).toEqual([])
    expect(functions.filter((word, i) => functions.indexOf(word) !== i || !/^[a-z0-9_]+$/.test(word)), engine).toEqual([])
  }
})
it('with 2,000 tables and a text of nearly 100,000 letters it answers in under a tenth of a second', () => {
  const tables = Array.from({ length: 2000 }, (_, no) => ({ lake: 'sales', name: `table_${no}`, columns: Array.from({ length: 40 }, (_, at): [string, string] => [`column_${at}_of_${no}`, 'int64']) }))
  const long = Array.from({ length: 900 }, (_, i) => `select a_${i}, sum(b_${i}) as total_${i} from sales.table_${i} t where t.column_${i % 40}_of_${i} > ${i};\n`).join('')
  for (const [last, finds] of [['select * from ta', 2000], ['select * from sales.table_7 t where t.', 40], ['select co', 3]] as const) {
    const took = Array.from({ length: 5 }, () => {
      const began = performance.now()
      expect(at(`${long}${last}¦`, { known: { ...LAKES, tables } })?.offers.length).toBeGreaterThanOrEqual(finds)
      return performance.now() - began
    })
    expect(Math.min(...took), last).toBeLessThan(100)
  }
})
