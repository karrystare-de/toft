import { Failure } from './api'

/** Put `text` on the clipboard, exactly as it is. `what` names it when the browser refuses;
 * `instead` says how else to get it. */
export const copyText = (text: string, what: string, instead = 'Select the text and copy it with Ctrl+C.'): Promise<void> =>
  put(() => navigator.clipboard.writeText(text), what, instead)

/** The same as a table (`html`), which Excel takes, and as `text` for every other program: both or
 * neither, as the text alone may be a formula there. */
export const copyTable = (text: string, html: string, what: string): Promise<void> => put(() => {
  const as = (type: string, of: string) => ({ [type]: new Blob([of], { type }) })
  // eslint-disable-next-line no-restricted-properties -- the clipboard's, and no document's
  return navigator.clipboard.write([new ClipboardItem({ ...as('text/plain', text), ...as('text/html', html) })])
}, what, 'Allow the clipboard for this address in the browser, and copy them again.')

async function put(write: () => Promise<void>, what: string, instead: string): Promise<void> {
  try {
    await write()
  } catch {
    throw new Failure({ code: 'NOT_COPIED', message: `the browser did not let the page copy ${what}`, hint: instead })
  }
}
