// happy-dom tells of a selection while it is being set, and an editor refuses that; a browser does it
// afterwards. So a test with an editor in it, or a page that may have one, asks for this file.
window.addEventListener('selectionchange', (event) => event.stopImmediatePropagation(), true)
