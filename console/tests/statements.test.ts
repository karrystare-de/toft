// Which words of a text Ctrl+Enter runs: a table of cases for each engine.
import { expect, it } from 'vitest'
import { statementAt, statementsOf } from '../src/editor/statements'

const ENGINES = ['oracle', 'postgres', 'sqlite', 'duckdb']
const cut = (sql: string, engine: string) => statementsOf(sql, engine).map(({ from, to }) => sql.slice(from, to))

it.each<[string, string[]]>([
  ['SELECT 1', ['SELECT 1']],
  ['SELECT 1;', ['SELECT 1']],
  ['SELECT 1; SELECT 2', ['SELECT 1', 'SELECT 2']],
  ['SELECT 1;\n;;\n ; SELECT 2;;', ['SELECT 1', 'SELECT 2']],
  ['', []],
  [' \n;\n-- nothing yet\n', []],
  ["SELECT ';', \"a;b\", 'it''s; ' ; SELECT 2", ["SELECT ';', \"a;b\", 'it''s; '", 'SELECT 2']],
  ['SELECT 1 -- one; two\n, 3; SELECT 2 /* a;b */', ['SELECT 1 -- one; two\n, 3', 'SELECT 2']],
  ['-- how many?\nSELECT 1;\n/* and; */ SELECT 2 -- done', ['SELECT 1', 'SELECT 2']],
  ["SELECT 1; SELECT 'open; SELECT 3", ['SELECT 1', "SELECT 'open; SELECT 3"]], // it is being typed
  ['SELECT 1; SELECT 2 /* open; SELECT 3', ['SELECT 1', 'SELECT 2']],
  ['BEGIN TRANSACTION; SELECT 1; COMMIT', ['BEGIN TRANSACTION', 'SELECT 1', 'COMMIT']],
  ['SELECT count(id FROM t; SELECT 2', ['SELECT count(id FROM t', 'SELECT 2']], // a bracket that is missing
  ["SELECT 'Hà Nội; \u{1f600}' AS nơi; SELECT đà", ["SELECT 'Hà Nội; \u{1f600}' AS nơi", 'SELECT đà']],
])('%j is the same statements on every engine', (sql, statements) => {
  for (const engine of ENGINES) expect(cut(sql, engine), engine).toEqual(statements)
})

const BLOCK = "BEGIN\n  UPDATE t SET a = 1;\n  COMMIT;\nEND;"
const FUNCTION = 'WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual;'
const TRIGGER = 'CREATE TRIGGER a AFTER INSERT ON t BEGIN SELECT 1; SELECT CASE WHEN 1 THEN 2 END; END'
const ATOMIC = 'CREATE OR REPLACE FUNCTION f() RETURNS int BEGIN ATOMIC SELECT 1; SELECT CASE WHEN true THEN 2 END; END'
it.each<[string, string, string[]]>([
  ['oracle', "SELECT q'[it's; so]', nq'!a;b!' FROM dual; SELECT 2", ["SELECT q'[it's; so]', nq'!a;b!' FROM dual", 'SELECT 2']],
  ['oracle', 'SELECT 1 /* a /* b */; SELECT 2 /* */', ['SELECT 1', 'SELECT 2']], // its comments don't nest
  ['oracle', `${BLOCK}\n/\nSELECT 2`, [BLOCK, 'SELECT 2']],
  ['oracle', `${BLOCK}\nSELECT 2`, [`${BLOCK}\nSELECT 2`]], // nothing says where it ends
  ['oracle', `DECLARE\n  n NUMBER;\n${BLOCK}\n / \nSELECT 2`, [`DECLARE\n  n NUMBER;\n${BLOCK}`, 'SELECT 2']],
  ['oracle', `<<main>> <<"Đầu">>\n${BLOCK}\n/\nSELECT 2`, [`<<main>> <<"Đầu">>\n${BLOCK}`, 'SELECT 2']], // names it
  ['oracle', `<<main>>\nDECLARE n NUMBER; ${BLOCK}\n/\nSELECT 2`, [`<<main>>\nDECLARE n NUMBER; ${BLOCK}`, 'SELECT 2']],
  ['oracle', `CREATE OR REPLACE PROCEDURE p IS ${BLOCK}\r\n/\r\nSELECT 2`, [`CREATE OR REPLACE PROCEDURE p IS ${BLOCK}`, 'SELECT 2']],
  ['oracle', `${FUNCTION}\n/\nSELECT 2;`, [FUNCTION, 'SELECT 2']],
  ...['PACKAGE p IS', 'package body p is', 'TYPE t AS OBJECT (a INT);', 'EDITIONABLE FUNCTION f RETURN INT IS', 'noneditionable trigger t before insert on o', 'EDITIONABLE PACKAGE BODY p IS']
    .flatMap((what) => ['CREATE', 'create or replace'].map((creates): [string, string, string[]] =>
      ['oracle', `${creates} ${what} ${BLOCK}\n/\nSELECT 2`, [`${creates} ${what} ${BLOCK}`, 'SELECT 2']])),
  ['oracle', 'BEGIN WORK; SELECT 2', ['BEGIN WORK', 'SELECT 2']],
  ['oracle', 'SELECT 8\n/ 2\nFROM dual; SELECT 2', ['SELECT 8\n/ 2\nFROM dual', 'SELECT 2']], // a division
  ['oracle', 'SELECT 8\n/ -- half\n2 FROM dual; SELECT 2', ['SELECT 8\n/ -- half\n2 FROM dual', 'SELECT 2']],
  ['oracle', 'WITH function AS (SELECT 1 FROM dual) SELECT 2 FROM function; SELECT 3', ['WITH function AS (SELECT 1 FROM dual) SELECT 2 FROM function', 'SELECT 3']],
  ['oracle', 'SELECT 1 FROM dual\n/\nSELECT 4 / 2 FROM dual', ['SELECT 1 FROM dual', 'SELECT 4 / 2 FROM dual']],
  ['oracle', 'CREATE TABLE t (a INT); SELECT 2', ['CREATE TABLE t (a INT)', 'SELECT 2']],
  ['postgres', "SELECT $$ a; 'b $$, $q$ $$; $q$, E'it\\'s;'; SELECT 2", ["SELECT $$ a; 'b $$, $q$ $$; $q$, E'it\\'s;'", 'SELECT 2']],
  ...['postgres', 'duckdb'].map((engine): [string, string, string[]] => // a tag may have any letter
    [engine, 'SELECT $Đ$;$Đ$, $a1đ$;$$;$a1đ$; SELECT 2', ['SELECT $Đ$;$Đ$, $a1đ$;$$;$a1đ$', 'SELECT 2']]),
  ['postgres', 'SELECT 1 /* a /* b; */ c; */; SELECT 2', ['SELECT 1', 'SELECT 2']],
  ['postgres', `${ATOMIC}; SELECT 2`, [ATOMIC, 'SELECT 2']],
  ['postgres', 'BEGIN; SELECT 1; END; SELECT 2', ['BEGIN', 'SELECT 1', 'END', 'SELECT 2']],
  ['postgres', 'SELECT 4\n/\n2', ['SELECT 4\n/\n2']],
  ['sqlite', 'SELECT [a;b], `c;d`; SELECT 2', ['SELECT [a;b], `c;d`', 'SELECT 2']],
  ['sqlite', `${TRIGGER}; SELECT 2`, [TRIGGER, 'SELECT 2']],
  ...['EXPLAIN ', 'explain query plan '].map((asks): [string, string, string[]] =>
    ['sqlite', `${asks}${TRIGGER.replace('TRIGGER', 'TEMP TRIGGER')}; SELECT 2`, [asks + TRIGGER.replace('TRIGGER', 'TEMP TRIGGER'), 'SELECT 2']]),
  ['duckdb', 'SELECT $$ a; $$, `c;d` /* a /* b; */ c; */; SELECT 2', ['SELECT $$ a; $$, `c;d`', 'SELECT 2']],
])('on %s, %j is cut as its own tools cut it', (engine, sql, statements) => {
  expect(cut(sql, engine)).toEqual(statements)
})

it.each<[string, number]>([
  ['|SELECT 1; SELECT 2', 1],
  ['SELECT 1|; SELECT 2', 1],
  ['SELECT 1;| SELECT 2', 1], // it was just typed
  ['SELECT 1; | SELECT 2', 1],
  ['SELECT 1; S|ELECT 2', 2],
  ['SELECT 1;\n|\nSELECT 2', 2],
  ['SELECT 1;\n-- the ne|xt\nSELECT 2', 2],
  ['SELECT 1; -- its o|wn\nSELECT 2', 2],
  ['SELECT 1; SELECT 2;|', 2],
  ['SELECT 1; SELECT 2;\n\n|', 2],
  ['SELECT 1; SELECT 2;\n;\n-- |', 2],
  ["SELECT ';|'; SELECT 2", 1],
  ['  |', 0],
])('at the cursor of %j is statement %i', (marked, no) => {
  const cursor = marked.indexOf('|')
  const sql = marked.replace('|', '')
  for (const engine of ENGINES) expect(statementAt(sql, statementsOf(sql, engine), cursor) + 1, engine).toBe(no)
})
it('and after a slash of Oracle’s it is the one that the slash ends', () => {
  const sql = 'SELECT 1\n/\nSELECT 2'
  const at = (cursor: number) => statementAt(sql, statementsOf(sql, 'oracle'), cursor) + 1
  expect([at(8), at(9), at(10), at(11)]).toEqual([1, 1, 1, 2])
})

it('a long text is cut in a moment', () => {
  const sql = `SELECT 'a;b' AS x FROM t; `.repeat(4000)
  const start = performance.now()
  expect(statementsOf(sql, 'oracle')).toHaveLength(4000)
  expect(performance.now() - start).toBeLessThan(1000)
})
