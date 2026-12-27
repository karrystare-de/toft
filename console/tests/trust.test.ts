// The word for how far a table's rows can be trusted: every case of the one rule that says it
// (screens/lakes/trust.ts). What `contract.tested` is, the plugin says: test_facts.py.
import { describe, expect, it } from 'vitest'
import type { Check, Last, Promised, Write } from '../src/screens/lakes/shapes'
import { type Group, type Known, type Trust, trustOf, wentOf } from '../src/screens/lakes/trust'

const at = (time: string) => `2026-12-22T${time}.000+00:00`
const NOW = Date.parse(at('18:00:00'))
/** A table whose newest version was made at 14:00 by the run R. */
const TABLE = { table: 'sales.orders', table_id: 'L/orders', run_id: 'R', at: at('14:00:00'), outside: false }
const RULES: Promised = { count: 4, id: 'C', checked_as: 'C@3.a1', tested: false, broken: null, fresh_for_s: null, others: [] }
const TESTED = { ...RULES, tested: true }
const HOUR = 3600
const run = (more: Partial<Write> = {}): Write => ({
  run_id: 'W', operation: 'dataset.write', status: 'failed', started_at: at('15:00:00'), finished_at: at('15:00:09'),
  opened_by: 'notebook', parent_operation: null, broken: null, contract_id: null, mode: 'append', refused: false, ...more,
})
const written = (write: Partial<Write>): Partial<Last> => ({ writes: { 'L/orders': run(write) } })
const named = (write: Partial<Write>): Partial<Last> => ({ named: { 'sales.orders': run(write) } })
const checked = (check: Partial<Check>, of = 'C@3.a1'): Partial<Last> => ({ checks: { [of]: run({ status: 'success', ...check }) } })
const known = (more: Partial<Last> = {}): Last => ({ writes: {}, named: {}, checks: {}, ...more })
const refusal = { refused: true, broken: '1:3', contract_id: 'C' }

type Case = [why: string, trust: Trust, group: Group | null, table: Partial<typeof TABLE> & { contract: Promised }, known: Known]
const CASES: Case[] = [
  // -- it may be said to be kept
  ['the write that made the rows tested them', 'kept', 'kept', { contract: TESTED }, known()],
  ['a check of the rows and the rules passed', 'kept', 'kept', { contract: RULES }, known(checked({}))],
  ['a program outside toft wrote them, and a check passed', 'kept', 'kept', { outside: true, run_id: '', contract: RULES }, known(checked({}))],
  ['a write was refused, and a later one was not', 'kept', 'kept', { contract: TESTED }, known(written({ ...refusal, finished_at: at('13:59:59') }))],
  ['the write failed once its rows were there', 'kept', 'kept', { contract: TESTED }, known(written({ run_id: 'R' }))],
  ['another lake’s table had a refused write', 'kept', 'kept', { contract: TESTED }, known({ writes: { 'M/orders': run(refusal) } })],
  ['a write was cancelled', 'kept', 'kept', { contract: TESTED }, known(written({ status: 'cancelled' }))],
  // -- it is known to be broken, or not to be known
  ['the last check found an error rule broken', 'broken', 'look', { contract: TESTED }, known(checked({ status: 'failed', broken: '1:2' }))],
  ['nobody tested the rows', 'unchecked', 'look', { contract: RULES }, known()],
  ['a check was of an earlier version', 'unchecked', 'look', { contract: RULES }, known(checked({}, 'C@2.b2'))],
  ['a check was of the same number, before the table was made anew', 'unchecked', 'look', { contract: RULES }, known(checked({}, 'C@3.b2'))],
  ['a check was of other rules', 'unchecked', 'look', { contract: RULES }, known(checked({}, 'B@3.a1'))],
  ['a program outside toft wrote them', 'outside', 'look', { outside: true, contract: RULES }, known()],
  // -- a warn rule
  ['the write broke a warn rule', 'warned', 'look', { contract: { ...TESTED, broken: '2:6' } }, known()],
  ['the check found a warn rule broken', 'warned', 'look', { contract: TESTED }, known(checked({ broken: '2:6' }))],
  ['the write could not run a rule', 'untested', 'look', { contract: { ...TESTED, broken: '4:- 2:6' } }, known()],
  ['the check could not run a rule', 'untested', 'look', { contract: TESTED }, known(checked({ broken: '4:-' }))],
  ['a write broke a warn rule, and a check since did not', 'kept', 'kept', { contract: { ...TESTED, broken: '2:6' } }, known(checked({}))],
  // -- a freshness rule, whose word is as old as its test
  ['its time has not passed', 'kept', 'kept', { contract: { ...TESTED, fresh_for_s: 5 * HOUR } }, known()],
  ['its time has passed since the version', 'stale', 'look', { contract: { ...TESTED, fresh_for_s: 3 * HOUR } }, known()],
  ['its time has passed, though a check passed before', 'stale', 'look', { contract: { ...TESTED, fresh_for_s: 3 * HOUR } }, known(checked({ started_at: at('16:59:59') }))],
  ['its time has passed, and a check passed after that', 'kept', 'kept', { contract: { ...TESTED, fresh_for_s: 3 * HOUR } }, known(checked({ started_at: at('17:00:01') }))],
  ['it is long since that check too', 'stale', 'look', { contract: { ...TESTED, fresh_for_s: HOUR } }, known(checked({ started_at: at('15:30:00') }))],
  ['it is stale, and a warn rule was broken', 'stale', 'look', { contract: { ...TESTED, broken: '2:6', fresh_for_s: HOUR } }, known()],
  // -- the last write
  ['a write runs', 'writing', 'kept', { contract: TESTED }, known(named({ status: 'running', finished_at: null }))],
  ['a write runs, of rows that nobody tested', 'writing', 'look', { contract: RULES }, known(named({ status: 'running', finished_at: null }))],
  ['a write runs, where there is no contract', 'writing', 'none', { contract: { count: 0 } }, known(named({ status: 'running', finished_at: null }))],
  ['the contract refused it', 'refused', 'look', { contract: TESTED }, known(written(refusal))],
  ['it began before the rows were written, and was refused after', 'refused', 'look', { contract: TESTED }, known(written({ ...refusal, started_at: at('13:00:00') }))],
  ['it failed before its rows were tested', 'failed', 'look', { contract: TESTED }, known(named({}))],
  ['its process was killed', 'failed', 'look', { contract: { count: 0 } }, known(named({ status: 'interrupted', finished_at: null }))],
  ['of two the one that ended last counts: the refused', 'refused', 'look', { contract: TESTED }, known({ ...written({ ...refusal, finished_at: at('16:00:00') }), ...named({}) })],
  ['of two the one that ended last counts: the failed', 'failed', 'look', { contract: TESTED }, known({ ...written(refusal), ...named({ finished_at: at('16:00:00') }) })],
  ['it failed, and the log does not say when the rows came', 'failed', 'look', { at: '', contract: RULES }, known(named({}))],
  // -- nothing to say of a contract
  ['it has none', 'none', 'none', { contract: { count: 0 } }, known()],
  ['it has none, and a program outside toft wrote it', 'outside', 'look', { outside: true, contract: { count: 0 } }, known()],
  ['it can’t be read', 'unreadable', 'look', { contract: { unreadable: true } }, known()],
  // -- until run history is there, no word stands that it could take back
  ['it is asked for', 'looking', null, { contract: TESTED }, 'looking'],
  ['it can’t be had', 'untold', null, { contract: TESTED }, 'untold'],
  ['it is asked for, where there is no contract', 'looking', null, { contract: { count: 0 } }, 'looking'],
  ['the contract can’t be read, whatever it says', 'unreadable', 'look', { contract: { unreadable: true } }, 'untold'],
]
describe('the word for a table’s rows', () => {
  it.each(CASES)('when %s: %s', (_, trust, group, more, history) => {
    const said = trustOf({ ...TABLE, ...more }, history, NOW)
    expect([said.trust, said.group]).toEqual([trust, group])
  })
  it.each([
    ['personal', null, TESTED], ['personal', null, RULES], ['none', 'none', { count: 0 }], ['unreadable', 'look', { unreadable: true }],
  ])('of personal’s, from a tenant, is %s, whatever the tenant’s own history says', (trust, group, contract) => {
    for (const history of [known(), known(checked({})), known({ ...written(refusal), ...named({}) }), 'looking', 'untold'] as const) {
      const said = trustOf({ ...TABLE, contract }, history, NOW, true)
      expect([said.trust, said.group, said.lastWrite, said.tested]).toEqual([trust, group, undefined, undefined])
    }
  })
  it('says what tested the rows, when, and how each rule went', () => {
    expect(trustOf({ ...TABLE, contract: { ...TESTED, broken: '4:- 2:6' } }, known(), NOW).tested).toEqual({
      by: 'write', run: 'R', at: TABLE.at, broken: [{ place: 4, violations: null }, { place: 2, violations: 6 }],
    })
    expect(trustOf({ ...TABLE, contract: TESTED }, known(checked({ run_id: 'K' })), NOW).tested).toEqual({ by: 'check', run: 'K', at: at('15:00:00'), broken: [] })
    expect(wentOf('10:3 11:1 +')).toEqual([{ place: 10, violations: 3 }, { place: 11, violations: 1 }])
  })
})
