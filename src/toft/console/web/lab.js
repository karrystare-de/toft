// The console's server puts this into JupyterLab's page (`toft.console.labs`), before anything of
// JupyterLab's own. The console's page is around it, on another address: neither can look into the
// other, so they tell each other what they must, in messages (`src/screens/notebooks/frames.ts`).
//
// It hands over the few keys that are the console's everywhere, and leaves every other one to
// JupyterLab. It says which notebook is in front and what is not saved, so that the console can show
// that notebook's jobs, and ask before anything is lost. It says so to the console's address alone,
// and does nothing for any other page. What runs here could say the same, as the output of a cell
// does: the console takes nothing from it but these keys and names.
(() => {
  const CONSOLE = document.currentScript.dataset.console
  const LOOK = 500 // ms
  const around = window.top
  if (around === window) return // a tab of its own: nobody is around it
  const tell = (said) => around.postMessage({ toft: 'lab', ...said }, CONSOLE)

  // -- the console's keys

  /** The console's name of the key, if it is one of its own; as `keys.ts` reads a key. */
  function nameOf({ altKey, code, ctrlKey, isComposing, key, metaKey, shiftKey }) {
    const is = (letter) => code === `Key${letter}` || key.toUpperCase() === letter
    if (isComposing || metaKey || altKey === ctrlKey) return null // both are AltGr, which types a sign
    if (ctrlKey) return shiftKey ? (code === 'Space' ? 'Ctrl+Shift+Space' : null) : is('K') ? 'Ctrl+K' : null
    if (shiftKey || code.startsWith('Numpad')) return null // Alt and a number there type a sign too
    if (is('E')) return 'Alt+E'
    const [digit] = /[1-9]$/.exec(code.startsWith('Digit') ? code : '') ?? /^[1-9]$/.exec(key) ?? []
    return digit ? `Alt+${digit}` : null
  }
  window.addEventListener('keydown', (event) => {
    const keys = nameOf(event)
    if (!keys) return
    event.preventDefault()
    event.stopImmediatePropagation()
    if (!event.repeat) tell({ keys })
  }, true)

  // -- what is open

  const shell = () => window.jupyterapp?.shell
  /** Every document that is open, once, however many tabs show it. */
  const documents = () => [...new Set([...shell()?.widgets('main') ?? []].flatMap(({ context }) => (context?.model ? [context] : [])))]
  const notSaved = () => documents().filter(({ model }) => model.dirty)
  const names = (some) => [...new Set(some.map(({ path }) => path))]
  let last = ''
  function look() {
    if (!shell()) return // not there yet
    const path = shell().currentWidget?.context?.path
    const said = { notebook: path?.endsWith('.ipynb') ? path : null, unsaved: names(notSaved()) }
    const now = JSON.stringify(said)
    if (now === last) return
    last = now
    tell(said)
  }
  setInterval(look, LOOK)

  // -- what the console asks for

  const canBeSaved = ({ contentsModel, model }) => !model.readOnly && contentsModel?.writable !== false
  async function save(saved) {
    await Promise.allSettled(notSaved().filter(canBeSaved).map((one) => one.save()))
    tell({ saved, left: names(notSaved()) })
  }
  let had = null // what had the keyboard when it went out of here: the browser forgets it
  window.addEventListener('focusout', ({ relatedTarget, target }) => { if (!relatedTarget) had = target }, true)
  /** The keyboard goes on where it was. In a notebook that is more than convenience: a cell that is
   * written in takes letters, and one that is only picked takes them as commands (D, D deletes it). */
  function take() {
    const at = document.activeElement
    if (at && at !== document.body) return
    if (had?.isConnected) had.focus()
    else shell()?.currentWidget?.activate()
  }
  window.addEventListener('message', ({ data, origin, source }) => {
    if (origin !== CONSOLE || source !== around || data?.toft !== 'console') return
    if (data.focus) take()
    if (typeof data.save === 'number') void save(data.save)
  })

  // The browser gives a frame of the console no window that it could fill later (the console's page
  // lets none have a hold on it), and that is how JupyterLab opens a file in a new tab.
  const open = window.open.bind(window)
  window.open = (address, ...how) => {
    if (address) return open(address, ...how)
    const go = (to) => { open(new URL(to, window.location.href).href, '_blank', 'noopener') }
    const location = { assign: go, replace: go, set href(to) { go(to) } }
    return { opener: null, get location() { return location }, set location(to) { go(to) } }
  }
})()
