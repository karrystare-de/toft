// The console's server puts this into JupyterLab's page (`toft.console.labs`), before anything of
// JupyterLab's own. The console's page is around it, on another address: neither can look into the
// other, so they tell each other what they must, in messages (`src/screens/notebooks/frames.ts`).
//
// It has JupyterLab go with the console's look, as long as its owner picked no theme there. It hands over
// the few keys that are the console's everywhere, and leaves every other one to JupyterLab, which it keeps
// from taking the keyboard while the reader is elsewhere. It says which notebook is in front, what is
// open and what of it is not saved, so that the console can show that notebook's jobs, and ask before
// anything is lost. It says so to the console's address alone, and says nothing in any other page. What runs
// here could say the same, as the output of a cell does: the console takes nothing from it but these keys and names.
(() => {
  // -- its theme

  /** JupyterLab goes with the console's look until its owner picks a theme in it: as long as none is set, its
   * page is told that the one of the look is. That one is taken out again of all that JupyterLab writes, so its
   * settings have only what somebody picked, and that whole. JupyterLab lets nobody pick the theme that shows
   * already, so what it writes with it is no pick. (Its "Adaptive Theme" would write each theme that it takes
   * by itself, and the first pick would only switch it off.) */
  const THEMES = '@jupyterlab/apputils-extension:themes'
  const SETTINGS = /\/api\/settings(?:\/([^?]+))?(?:\?|$)/
  const looks = window.matchMedia('(prefers-color-scheme: dark)')
  const isPicked = (settings) => 'theme' in settings || settings['adaptive-theme'] === true
  let kept = {} // its settings, as they are written
  let told = null // the theme that JupyterLab was told, when none is picked
  let still = [] // and those that it may have besides, while it comes from one to the other

  async function withTheme(answer) {
    try {
      const said = await answer.clone().json()
      const its = said.schema ? said : said.settings.find(({ id }) => id === THEMES)
      const { schema: { properties }, settings } = its
      const prefers = `preferred-${looks.matches ? 'dark' : 'light'}-theme`
      const theme = isPicked(settings) ? null : settings[prefers] ?? properties[prefers].default
      if (theme) {
        properties.theme.default = theme // so its settings page finds nothing changed
        its.settings = { ...settings, theme }
        its.raw = JSON.stringify(its.settings, null, 4)
      }
      kept = settings
      told = theme
      return theme ? new Response(JSON.stringify(said), answer) : answer
    } catch {
      return answer // not the settings that are known: as they came
    }
  }
  const same = (some, others) => JSON.stringify(Object.entries(some).sort()) === JSON.stringify(Object.entries(others).sort())
  /** What JupyterLab writes, without a theme that it was only told; null when that leaves nothing new. */
  async function picked(asked) {
    const { raw } = await asked.clone().json()
    let settings
    try {
      settings = JSON.parse(raw.replace(/^\s*\/\/.*$/gm, '')) // JupyterLab's own words are over each
    } catch {
      return asked // a text that its owner wrote
    }
    if (!settings.theme || ![told, ...still].includes(settings.theme)) return asked
    delete settings.theme
    if (same(settings, kept)) return null
    const body = JSON.stringify({ raw: JSON.stringify(settings, null, 4) })
    return new Request(asked.url, { method: 'PUT', headers: asked.headers, body })
  }

  const { fetch } = window
  window.fetch = async (...asked) => {
    const [, one] = SETTINGS.exec(asked[0]?.url) ?? [null, null]
    const isTheirs = !!one && decodeURIComponent(one) === THEMES
    if (isTheirs && asked[0].method === 'PUT') {
      const its = await picked(asked[0])
      return its ? fetch.call(window, its) : new Response(null, { status: 204 })
    }
    const answer = await fetch.apply(window, asked)
    return (one === undefined || isTheirs) && asked[0].method === 'GET' && answer.ok ? withTheme(answer) : answer
  }

  /** As the look turns, JupyterLab is made to take its theme. It reads its settings again then, and shows what it
   * is told, once that one's styles are there. A turn back meanwhile finds the old one, and nothing to do: so it
   * is looked at once more, a while after. */
  const AGAIN = 1000 // ms
  async function follow(tries = 3) {
    const { commands, restored, serviceManager } = window.jupyterapp
    await restored
    const before = told
    still = [before]
    try {
      const { settings: { theme } } = await serviceManager.settings.fetch(THEMES)
      if (theme !== told || theme === document.body.dataset.jpThemeName) return
      still = [before, theme]
      if (tries) setTimeout(turns, AGAIN, tries - 1)
      await commands.execute('apputils:change-theme', { theme })
    } finally {
      still = []
    }
  }
  let done = Promise.resolve()
  const turns = (tries) => { done = done.then(() => follow(tries)).catch(() => undefined) } // or it keeps the one it has
  looks.addEventListener('change', () => { if (window.jupyterapp) turns() })
  const begins = setInterval(() => { // the look may have turned while it was read
    if (!window.jupyterapp) return
    clearInterval(begins)
    turns()
  }, 500)

  const CONSOLE = document.currentScript.dataset.console
  const LOOK = 500 // ms
  const around = window.top
  if (around === window) return // a tab of its own: nobody is around it
  const tell = (said) => around.postMessage({ toft: 'lab', ...said }, CONSOLE)

  // -- the console's keys

  /** The console's name of the key, if it is one of its own; as `keys.ts` reads a key. */
  function nameOf({ altKey, code, ctrlKey, isComposing, key, metaKey, shiftKey }) {
    const is = (letter) => code === `Key${letter}` || key.toUpperCase() === letter
    if (key === 'F1' && !altKey && !ctrlKey && !metaKey && !shiftKey) return 'F1' // JupyterLab has nothing on it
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
  /** What is in front. JupyterLab knows of none until the keyboard was in there. */
  const front = () => {
    const now = shell()?.currentWidget
    if (now && now.isVisible !== false) return now // one the console opened is in front without the keyboard
    return [...shell()?.widgets('main') ?? []].find(({ isVisible }) => isVisible) ?? now
  }
  /** Every document that is open, once, however many tabs show it. */
  const documents = () => [...new Set([...shell()?.widgets('main') ?? []].flatMap(({ context }) => (context?.model ? [context] : [])))]
  /** One that is still read counts as changed there, though nobody could write in it yet. */
  const isChanged = ({ isReady, model }) => isReady && model.dirty
  const notSaved = () => documents().filter(isChanged)
  const names = (some) => [...new Set(some.map(({ path }) => path))]
  let last = ''
  function look() {
    if (!shell()) return // not there yet
    const path = front()?.context?.path
    const said = { notebook: path?.endsWith('.ipynb') ? path : null, open: names(documents()), unsaved: names(notSaved()) }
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

  /** Have a notebook in front, once JupyterLab is all there. */
  async function bring(path) {
    try {
      await window.jupyterapp.restored
      await window.jupyterapp.commands.execute('docmanager:open', { path })
      tell({ opened: path })
    } catch {
      tell({ notOpened: path })
    }
  }
  /** Close one that the console took back, with the kernel that JupyterLab started for it: unless
   * something was written in it since, which only the reader closes. */
  async function close(path) {
    const its = [...shell()?.widgets('main') ?? []].filter(({ context }) => context?.path === path)
    if (!its.length || its.some(({ context }) => isChanged(context))) return
    await its[0].context.sessionContext?.shutdown().catch(() => undefined) // it may have none
    for (const one of its) one.close()
  }

  // -- the keyboard

  let had = null // what had it when it went out of here: the browser forgets it
  let wanted = null // what asked for it since
  window.addEventListener('focusout', ({ relatedTarget, target }) => { if (!relatedTarget) had = target }, true)
  /** JupyterLab gives it to a cell or a question of its own whenever that suits it: as it opens,
   * when a cell is done. From here it would take it from the console's page, and what is written
   * there would go on in the notebook, as commands. So it waits until the reader comes. */
  let clicked = false // the reader comes by a click, and what was clicked asks for it itself
  window.addEventListener('mousedown', () => {
    clicked = true
    setTimeout(() => { clicked = false })
  }, true)
  const { focus } = window.HTMLElement.prototype
  window.HTMLElement.prototype.focus = function (...how) {
    if (clicked || document.hasFocus()) focus.apply(this, how)
    else waits(this)
  }
  function waits(element) { wanted = element }
  function giveWanted() {
    const to = wanted
    wanted = null
    if (to?.isConnected) to.focus({ preventScroll: true }) // a click that brought it here finds what it was on
  }
  window.addEventListener('focus', giveWanted)
  /** The keyboard goes on where it was. In a notebook that is more than convenience: a cell that is
   * written in takes letters, and one that is only picked takes them as commands (D, D deletes it). */
  function take() {
    const nowhere = () => !document.activeElement || document.activeElement === document.body
    giveWanted()
    if (nowhere() && had?.isConnected) had.focus()
    if (nowhere()) front()?.activate()
  }
  window.addEventListener('message', ({ data, origin, source }) => {
    if (origin !== CONSOLE || source !== around || data?.toft !== 'console') return
    if (data.focus) take()
    if (typeof data.save === 'number') void save(data.save)
    if (typeof data.open === 'string') void bring(data.open)
    if (typeof data.close === 'string') void close(data.close)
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
