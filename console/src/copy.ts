import { Failure } from './api'

/** Put `text` on the clipboard, exactly as it is. `what` names it when the browser refuses;
 * `instead` says how else to get it. */
export async function copyText(text: string, what: string, instead = 'Select the text and copy it with Ctrl+C.'): Promise<void> {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    throw new Failure({ code: 'NOT_COPIED', message: `the browser did not let the page copy ${what}`, hint: instead })
  }
}
