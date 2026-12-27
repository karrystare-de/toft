// Before each test file (`vite.config.ts`). Vue and its router keep what every component does until the
// browser's Vue devtools ask for it, and Vue gives up on those after three seconds: of the page's clock,
// which is made up here and ends with its test. So each page that a file opened stayed in memory. These
// devtools take it all and keep nothing.
Object.assign(globalThis, { __VUE_DEVTOOLS_GLOBAL_HOOK__: { emit: () => undefined } })
// No key and no click of a test opens the print dialog: it was open, and is closed again.
Object.assign(globalThis, { print: () => { dispatchEvent(new Event('beforeprint')); dispatchEvent(new Event('afterprint')) } })
