// What the page of a template does with its text (`screens/templates/rules.ts`): what it fills in, as
// the server does (`toft_docs.fill_ins`), and how a section moves, goes and comes.
import { describe, expect, it } from 'vitest'
import { shortDay } from '../src/days'
import SHARED from './fillins.json'
import { changedBy, filled, headingAt, moved, sectionsOf, shownLines, unknownIn, unnamedIn, usedIn, without, withOneMore } from '../src/screens/templates/rules'

const GIVEN = { date: '2026-12-22', title: 'Pay {{date}}', initiative: 'Billing' }
const TEXT = '# {{title}}\n\nFirst words.\n\n## Context\n\n<!-- why -->\n\n## Decision\n\n- [ ] one\n\n### Under it\n\nmore\n\n## Consequences\n'

describe('what is filled in', () => {
  it('is each once, whatever a title says, in any letters and with blanks', () => {
    expect(filled('{{ Title }} on {{date}} for {{INITIATIVE}}', GIVEN)).toBe('Pay {{date}} on 2026-12-22 for Billing')
  })
  it('stays text after a backslash, and is not one of those it has', () => {
    expect(filled('say \\{{date}} and {{date}}', GIVEN)).toBe('say {{date}} and 2026-12-22')
    expect(usedIn('\\{{date}} {{initiative}} {{Title}} {{title}}')).toEqual(['title', 'initiative'])
  })
  it('names the first that there is none of, with its line and the nearest', () => {
    const wrong = unknownIn('# {{title}}\n\nby {{ titel }} and {{nobody}}')
    expect(wrong).toMatchObject({ line: 3, word: 'titel', near: 'title' })
    expect(wrong?.fix && changedBy('# {{title}}\n\nby {{ titel }} and {{nobody}}', wrong.fix)).toBe('# {{title}}\n\nby {{title}} and {{nobody}}')
    expect(unknownIn('{{nobody at all}}')).toMatchObject({ word: 'nobody at all', near: null, fix: null })
    expect(unknownIn('{{}}')).toMatchObject({ word: '', line: 1 })
    expect(unknownIn('{{title}} \\{{nobody}} {{\n}}')).toBeNull()
  })
})

describe('the page and the server say the same', () => {
  const given = { date: shortDay(SHARED.day, ''), title: SHARED.title, initiative: SHARED.initiative }
  it.each(SHARED.texts)('of $text', ({ text, filled: becomes, used, unknown, near, unnamed }) => {
    expect([unknownIn(text)?.line, unnamedIn(text)?.line]).toEqual([unknown, unnamed])
    expect(unknownIn(text)?.near ?? undefined).toBe(near)
    if (becomes !== undefined) expect([filled(text, given), usedIn(text)]).toEqual([becomes, used])
  })
})

describe('its sections', () => {
  it('are its headings of the second level, each with all under it', () => {
    expect(sectionsOf(TEXT).map(({ title, from, to }) => [title, TEXT.slice(from, to).length > 3])).toEqual([['Context', true], ['Decision', true], ['Consequences', true]])
    expect(sectionsOf('```\n## no\n```\n## yes\n# Another title\ntext').map(({ title, to }) => [title, to])).toEqual([['yes', 21]])
  })
  it('know the one whose heading the cursor is on', () => {
    expect([TEXT.indexOf('## Decision'), TEXT.indexOf('Decision') + 3, TEXT.indexOf('- [ ]'), 0].map((at) => headingAt(TEXT, at))).toEqual([1, 1, -1, -1])
  })
  it('move with what is under them, and no letter goes', () => {
    const up = moved(TEXT, 2, -1)
    const now = up && changedBy(TEXT, up)
    expect(now).toBe('# {{title}}\n\nFirst words.\n\n## Context\n\n<!-- why -->\n\n## Consequences\n\n## Decision\n\n- [ ] one\n\n### Under it\n\nmore\n')
    expect(up && now?.slice(up.cursor).startsWith('## Consequences')).toBe(true)
    const back = now && moved(now, 1, 1)
    expect(back && changedBy(now, back)).toBe(TEXT)
    expect(back && changedBy(now, back).slice(back.cursor).startsWith('## Consequences')).toBe(true)
  })
  it('move nowhere past the first and the last', () => {
    expect([moved(TEXT, 0, -1), moved(TEXT, 2, 1), moved(TEXT, 5, 1), moved(TEXT, -1, 1)]).toEqual([null, null, null, null])
  })
  it('move where the last one ends without a line', () => {
    const text = '## One\nfirst\n\n## Two\nlast'
    const down = moved(text, 0, 1)
    expect(down && changedBy(text, down)).toBe('## Two\nlast\n\n## One\nfirst')
  })
  it('go with what is under them', () => {
    const middle = without(TEXT, 1)
    expect(middle && changedBy(TEXT, middle)).toBe('# {{title}}\n\nFirst words.\n\n## Context\n\n<!-- why -->\n\n## Consequences\n')
    const last = without(TEXT, 2)
    expect(last && changedBy(TEXT, last)).toBe('# {{title}}\n\nFirst words.\n\n## Context\n\n<!-- why -->\n\n## Decision\n\n- [ ] one\n\n### Under it\n\nmore\n')
    const only = without('## One\n\nmore\n', 0)
    expect(only && changedBy('## One\n\nmore\n', only)).toBe('')
    expect(without(TEXT, 3)).toBeNull()
  })
  it('get one more at the end, with the cursor where its name goes', () => {
    const more = withOneMore(TEXT)
    const now = changedBy(TEXT, more)
    expect(now.endsWith('## Consequences\n\n## ')).toBe(true)
    expect(more.cursor).toBe(now.length)
    expect(changedBy('', withOneMore(''))).toBe('## ')
  })
  it('without a name are found by their line, and taken out', () => {
    const text = '## One\n\n##\n\nmore\n'
    const wrong = unnamedIn(text)
    expect([wrong?.line, wrong && changedBy(text, wrong.fix)]).toEqual([3, '## One\n\n\nmore\n'])
    const last = unnamedIn('## One\n\n## ')
    expect(last && changedBy('## One\n\n## ', last.fix)).toBe('## One\n')
    expect([unnamedIn('```\n##\n```\n## a\n#hash'), unnamedIn('')]).toEqual([null, null])
    expect(unnamedIn('### ##')).toMatchObject({ line: 1 })
  })
})

it('a new one shows without the signs of its text', () => {
  expect(shownLines('# T\n\n## Goals\n- [ ] a\n- b\n```\n- c\n```')).toEqual([
    { is: 'title', text: 'T' }, { is: 'text', text: '' }, { is: 'head', text: 'Goals' }, { is: 'box', text: 'a' }, { is: 'item', text: 'b' },
    { is: 'code', text: '```' }, { is: 'code', text: '- c' }, { is: 'code', text: '```' },
  ])
})
