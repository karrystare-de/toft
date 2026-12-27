// happy-dom tells of a selection while it is being set, and an editor refuses that; a browser does it
// afterwards. So a test with an editor in it, or a page that may have one, asks for this file.
window.addEventListener('selectionchange', (event) => event.stopImmediatePropagation(), true)

// A shadow root has no active element while the focus is in another one's; happy-dom throws.
const active = Object.getOwnPropertyDescriptor(ShadowRoot.prototype, 'activeElement')
Object.defineProperty(ShadowRoot.prototype, 'activeElement', {
  configurable: true,
  get(this: ShadowRoot): unknown {
    try {
      return active?.get?.call(this) ?? null
    } catch {
      return null
    }
  },
})
