// What the tests' own page does with a test that goes on after its time: Vitest fails it and begins the
// next one, but doesn't stop it. Its presses reached the next test's page, and one slow test failed eleven.
import { expect, it } from 'vitest'
import { close, open } from './page'

it('a page that was closed takes no press, click or text more, and the next one is as it was', async () => {
  const gone = await open('/l/acme/runs')
  close()
  const page = await open('/l/acme/tenants')
  await expect(gone.press('Ctrl+K')).rejects.toThrow('closed')
  await expect(gone.click(document.body)).rejects.toThrow('closed')
  await expect(gone.fill('Search and commands', 'x')).rejects.toThrow('closed')
  expect(() => gone.button('Search')).toThrow('closed')
  expect(page.all('dialog, .palette')).toEqual([])
  close()
})
