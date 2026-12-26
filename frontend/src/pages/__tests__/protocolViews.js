/** The views the protocol pages load on demand, loaded with the test file: a test waits for data, never for a module. */
const load = () => Promise.all(Object.values(import.meta.glob(['../acme/**/*View.jsx', '../acme/client/*Dialog.jsx', '../acme/client/ProxyAssistant.jsx', '../scep/*.jsx', '../est/*.jsx', '../tsa/*.jsx', '../crlocsp/*.jsx'])).map((m) => m()))
await load()
