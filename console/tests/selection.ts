// happy-dom tells of a selection while it is being set, and an editor refuses that; a browser does it
// afterwards. So a test with an editor in it, or a page that may have one, asks for this file.
window.addEventListener('selectionchange', (event) => event.stopImmediatePropagation(), true)

// Where the focus is in the shadow of another element, a browser answers null; happy-dom falls over it.
const active = Object.getOwnPropertyDescriptor(ShadowRoot.prototype, 'activeElement')?.get
Object.defineProperty(ShadowRoot.prototype, 'activeElement', {
  configurable: true,
  get(this: ShadowRoot) {
    const there = document.activeElement?.shadowRoot
    return there && there !== this ? null : active?.call(this) as Element | null
  },
})
