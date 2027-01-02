// What an answer leaves out, it says in its warnings: every screen shows them, without its own code.
import { afterEach, expect, it } from 'vitest'
import { artifactOf, formOf, REAL } from './answers'
import { type Answers, close, later, open, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const ONE = artifactOf('linked')
const ID = ONE.artifact.id
const OLD = { code: 'CATALOG_OUTDATED', message: 'personal’s artifacts are of an older toft', hint: 'Run toft doctor.' }
const warned = (answer: object) => ({ ...answer, warnings: [OLD] })
const ANSWERS: Answers = {
  [`${LEVEL}/artifacts`]: warned(REAL.artifacts), [`${LEVEL}/artifacts/counts`]: warned(REAL.artifact_counts),
  [`${LEVEL}/artifacts/${ID}`]: warned(ONE), [`${LEVEL}/artifacts/${ID}/runs`]: { runs: [], more: false },
  [`${LEVEL}/views`]: warned(REAL.views), [`${LEVEL}/pages`]: warned(REAL.pages), [`${LEVEL}/search`]: warned(REAL.search),
  [`${LEVEL}/commands`]: warned({ operations: REAL.operations }), [`${LEVEL}/commands/storage.create`]: warned(formOf('storage.create')),
  [`${LEVEL}/runs`]: warned({ runs: [], more: false }), [`${LEVEL}/sessions`]: warned({ sessions: [] }),
  [`${LEVEL}/search/matches`]: warned({ artifacts: 0, more: false }),
  '/api/levels/personal/search/matches': { artifacts: 1, more: false },
}
type Page = Awaited<ReturnType<typeof open>>
const shown = (page: Page, within = '') => page.all(`${within} .warnings li`).map((e) => e.textContent?.replace(/\s+/g, ' ').trim())
const SAID = 'CATALOG_OUTDATED personal’s artifacts are of an older toft How to fix: Run toft doctor.'

it.each(['artifacts', `artifacts/${ID}`, 'search', 'commands/storage.create', 'runs', 'sessions'])(
  'are shown on %s, once', async (address) => {
    const page = await open(`/l/acme/${address}`, ANSWERS, address === 'search' ? { text: 'sales' } : {})
    await later(500)
    expect(shown(page)).toEqual([SAID])
    expect(page.the('.warnings', '').closest('[role=status]')).not.toBeNull()
  })

it('go when an answer has none any more, and with the page that asked', async () => {
  const page = await open('/l/acme/artifacts', ANSWERS)
  expect(shown(page)).toEqual([SAID])
  for (const [address, answer] of [['artifacts', REAL.artifacts], ['artifacts/counts', REAL.artifact_counts], ['views', REAL.views], ['pages', REAL.pages]] as const) {
    page.answers[`${LEVEL}/${address}`] = answer
  }
  await later(60_000)
  expect(shown(page)).toEqual([])
  page.answers[`${LEVEL}/artifacts`] = warned(REAL.artifacts)
  await later(30_000)
  expect(shown(page)).toEqual([SAID])
  await page.click(page.the('nav a', 'Vault'))
  expect(shown(page)).toEqual([])
})

it('are shown in Ctrl+K, which covers the page', async () => {
  const page = await open('/l/acme/vault', { ...ANSWERS, [`${LEVEL}/pages`]: REAL.pages })
  await page.press('Ctrl+K')
  expect(shown(page, '.palette')).toEqual([SAID])
  await page.fill('Search and commands', 'sales')
  await later(500)
  expect(shown(page, '.palette')).toEqual([SAID])
  expect(shown(page)).toHaveLength(1)
  // under the rows, not among them: a long list would hide it
  expect(shown(page, '.palette-list')).toEqual([])
})

it('of what is pinned and recent are shown by the page, which has the menu, and in Ctrl+K too', async () => {
  const page = await open('/l/acme/vault', { ...ANSWERS, [`${LEVEL}/views`]: REAL.views, [`${LEVEL}/commands`]: { operations: REAL.operations } })
  expect(shown(page)).toEqual([SAID])
  await page.press('Ctrl+K')
  expect([shown(page, 'main'), shown(page, '.palette')]).toEqual([[SAID], [SAID]])
})

it.each(['a page', 'Ctrl+K'])('are said with a level’s count in Global: 0 would be untrue (%s)', async (where) => {
  const page = await (where === 'a page' ? open('/global/search', ANSWERS, { text: 'sales' }) : open('/global', ANSWERS))
  if (where === 'Ctrl+K') {
    await page.press('Ctrl+K')
    await page.fill('Search and commands', 'sales')
  }
  await later(500)
  const acme = page.the(where === 'a page' ? '.level' : '.palette-pick', 'acme').textContent
  expect(acme).toContain('0 matches')
  expect(acme).toContain('maybe not all: its page says why') // and not what was left out: that may have a name
})

it('of a change are said with it', async () => {
  const page = await open(`/l/acme/artifacts/${ID}`, { ...ANSWERS, [`POST ${LEVEL}/artifacts/${ID}/status`]: warned(REAL.changed) })
  await page.press('Delete')
  await settled()
  expect(shown(page, '.notice')).toEqual([SAID])
})
