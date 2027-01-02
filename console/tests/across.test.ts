// What Global says of each level (`src/across.ts`): a count, or that it can't say it now, and never what a level calls
// its things. Why a level can't say it is in the server's words, which may name them.
import { afterEach, describe, expect, it } from 'vitest'
import { close, open, refused, type ShownPage } from './page'

afterEach(close)

const LINKED = refused(403, 'PATH_OUTSIDE_SCOPE', "scope 'quiet-deal''s folder leads out of the tenant's files folder through a link", 'Remove the link.') // as the server says it
const line = (page: ShownPage, level: string) => page.the(`[data-row="${level}"]`, '').textContent?.replace(/\s+/g, ' ')

describe('a level in Global', () => {
  it('that can’t be counted says so and where to read why, and no name', async () => {
    const page = await open('/global/lakes', { '/api/levels/acme/lakes/count': LINKED, '/api/levels/borealis/lakes/count': { lakes: 2, tables: 30 }, '/api/levels/personal/lakes/count': { lakes: 0, tables: 0 } })
    expect(line(page, 'acme')).toContain('can’t say now: its page says why')
    expect(line(page, 'borealis')).toContain('2 lakes')
    expect(page.text).not.toContain('quiet-deal')
  })
  it('that is busy does so too, and is asked once more with Try again', async () => {
    const page = await open('/global/lakes', {
      '/api/levels/acme/lakes/count': refused(503, 'LEVEL_BUSY', 'acme is busy with “Close of quiet-deal”', 'Wait for it.'),
      '/api/levels/borealis/lakes/count': { lakes: 2, tables: 30 }, '/api/levels/personal/lakes/count': { lakes: 0, tables: 0 },
    })
    expect(line(page, 'acme')).toContain('can’t say now: its page says why')
    expect(page.text).not.toContain('quiet-deal')
    page.answers['/api/levels/acme/lakes/count'] = { lakes: 1, tables: 3 }
    await page.click(page.button('Try again'))
    expect(line(page, 'acme')).toContain('1 lake')
  })
  it('that knows a part says that, and that there may be more', async () => {
    const said = { artifacts: 3, more: false, warnings: [{ code: 'INDEX_STALE', message: 'this list is without the tasks: “Close of quiet-deal” is not in the index', hint: 'Repair it.' }] }
    const page = await open('/global/search', { '/api/levels/acme/search/matches': said, '/api/levels/borealis/search/matches': { artifacts: 1, more: false }, '/api/levels/personal/search/matches': { artifacts: 0, more: false } })
    await page.type('Search every level', 'close')
    expect(line(page, 'acme')).toContain('3 matches · maybe not all: its page says why')
    expect(line(page, 'borealis')).toMatch(/1 match$/)
    expect(page.text).not.toContain('quiet-deal')
  })
  it('of a console that does not answer says that, as it is no level’s own', async () => {
    const page = await open('/global/lakes', { '/api/levels/acme/lakes/count': () => { throw new TypeError('no connection') }, '/api/levels/borealis/lakes/count': { lakes: 2, tables: 30 }, '/api/levels/personal/lakes/count': { lakes: 0, tables: 0 } })
    expect(line(page, 'acme')).toContain('the console does not answer')
  })
})
