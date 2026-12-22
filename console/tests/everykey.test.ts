// Every address of the console, with all its buttons there: each shows its key, and no key is
// for two things. A new page gets its line in `SAMPLES`.
import { afterEach, expect, it } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import readme from '../README.md?raw'
import { useKey } from '../src/keys'
import { changed } from '../src/notices'
import { GLOBAL, GROUPS } from '../src/screens'
import { type Answers, close, open, refused, row, settled } from './page'

afterEach(close)
const RUNS = '/api/levels/acme/runs'
/** What each page is shown with: its address after the level, and what the server says there, so
 * that every button it can have is there. */
const SAMPLES: Record<string, { at: string; answers: Answers }> = {
  runs: {
    at: 'runs?status=failed',
    answers: { [RUNS]: { runs: [row('A'), row('B', { status: 'failed' })], more: true } },
  },
  sessions: {
    at: 'sessions',
    answers: { '/api/levels/acme/sessions': { sessions: [{ token: 'T', jobs: [], expires_at: null }] } },
  },
  'runs/:runId': {
    at: 'runs/A',
    answers: {
      [`${RUNS}/A`]: { run_id: 'A', operation: 'x.y', status: 'running', job: true, params: {}, children: [], artifacts: [] },
      [`${RUNS}/A/log`]: { log: 'one\n', start: 5, end: 9, size: 9, live: true },
    },
  },
}
const SCREENS = GROUPS.flatMap((group) => group.screens)
const addresses = [
  ...SCREENS.flatMap((screen) => (screen.pages ?? [screen]).map(({ path }) => ({
    path, address: `/l/acme/${SAMPLES[path]?.at ?? path}`, answers: SAMPLES[path]?.answers ?? {},
  }))),
  { path: GLOBAL.path, address: '/global', answers: {} },
]

/** The page with a notice that can be undone and a question that got no answer. */
async function all(address: string, answers: Answers) {
  const page = await open(address, { [`${RUNS}/counts`]: refused(500, 'X', 'no counts', 'Look.'), ...answers })
  changed('Moved', async () => {})
  await settled()
  return page
}
const keysOf = (page: Awaited<ReturnType<typeof open>>) =>
  page.all('.keys:not(.focused)').map((hint) => [...hint.querySelectorAll('kbd')].map((k) => k.textContent).join('+'))

it.each(addresses)('$address: every button shows its key, and no key is twice', async ({ path, address, answers }) => {
  const built = SCREENS.some((screen) => screen.pages?.some((page) => page.path === path))
  expect(!built || path in SAMPLES, `give ${path} its line in SAMPLES`).toBe(true)
  const page = await all(address, answers)
  const buttons = page.all('button')
  expect(buttons.length).toBeGreaterThan(5)
  for (const button of buttons) expect(button.querySelector('kbd'), button.textContent ?? '').not.toBeNull()
  const keys = keysOf(page)
  expect(keys.filter((key, at) => keys.indexOf(key) < at)).toEqual([])
})

it('the keys the README says the shell takes are those it takes', async () => {
  const page = await all('/l/acme/vault', {})
  const [, said = ''] = /The shell has ([^.]*)\./.exec(readme.replace(/\s+/g, ' ')) ?? []
  const taken = [...said.matchAll(/`([^`]+)`/g)].map(([, key]) => key)
  const ownKeys = ['Alt+B'] // this page's own
  const levels = Array.from({ length: 9 }, (_, at) => `Alt+${at + 1}`)
  expect(taken.filter((key) => key !== 'Alt+1' && key !== 'Alt+9').sort()).toEqual(
    keysOf(page).filter((key) => ![...levels, ...ownKeys].includes(key)).sort(),
  )
})

it('a key for two things in one view is an error the page shows', async () => {
  const vault = SCREENS.find((screen) => screen.path === 'vault') ?? GLOBAL
  const twice = ref(true)
  vault.pages = [{
    path: 'vault', title: 'Vault',
    view: defineComponent(() => {
      const none = () => undefined
      useKey(() => 'Alt+J', none)
      useKey(() => (twice.value ? 'Alt+J' : 'Alt+V'), none, () => false) // also one that can't be pressed now
      return () => h('p', 'here')
    }),
  }]
  try {
    const page = await open('/l/acme/vault')
    expect(page.the('main', '').textContent).toContain('here')
    expect(page.the('[role=alert]', '').textContent).toContain('PAGE_FAILED')
    expect(String(page.threw())).toContain('Alt+J')
    twice.value = false
    await settled()
    expect(page.threw()).toBeNull()
  } finally {
    delete vault.pages
  }
})
