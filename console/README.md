# The console's front end

The page of `toft console`: Vue 3, TypeScript and Vite. Its server, and what the console does for
the person using it, are in [src/toft/console/README.md](../src/toft/console/README.md).

You need Node (22.18 or later) only to change it. The build is committed, in
`src/toft/console/web/`, with the licence notices of the packages in it (`licences.md`, which the
build writes).

```sh
cd console
npm ci --ignore-scripts         # the packages the lock file names, none of their scripts run
npm run check                   # lint, types and tests, as CI runs them
npm run build                   # writes ../src/toft/console/web: commit it with your change
npm run dev                     # builds again at every change: start toft console again to see it
```

CI builds the page again and fails when it is not what is committed.

## Where things are

| Path | What it has |
| --- | --- |
| `src/screens.ts` | Every screen, in the navigation's order: its number, name, address and pages. |
| `src/screens/<name>/` | A screen's pages, and what only they use. |
| `src/shell/` | What is around every page: the navigation, the header, Global. |
| `src/levels.ts` | The levels there are. `pageIn(level, 'runs', id)`: every page's address (ESLint refuses one built by hand). |
| `src/components/` | The parts screens are made from. A `toft` command is a `TypedCommand`, so it works as it is typed. |
| `src/api.ts` | `get`, `post` and `inLevel`: asking the server. `Failure`: why not, with its hint. |
| `src/poll.ts` | `usePoll`: ask now and again while the page is open and seen. The shell shows what it could not ask, with **Try again** (`shell/NotAnswered.vue`). |
| `src/filters.ts` | `useFilters`: a list screen's filters, kept in the address, and typed text that waits for a pause. |
| `src/list.ts` | `useList`: the rows of a list screen, the newest asked again and again, older ones a page at a time. Never a gap, nor a row of other filters. |
| `src/visits.ts` | `useKept`: what the browser's back and forward give a page at once, so the reader's place in it holds. A list's rows are kept by `useList`. |
| `src/counts.ts`, `src/time.ts` | What `runs.counts` says; moments and today, in the reader's own time. |
| `src/notices.ts` | `attempt` a change, then say it was `changed`, with its undo. |
| `src/keys.ts`, `src/text.ts` | The keyboard; text of other programs. |
| `tests/` | The whole page, with a server made up for the test (`tests/page.ts`). `tests/answers.json` is what the real server answers. |

## Add a screen

Its server part comes first: "Add a screen" in the server's README. Then:

1. Write its view, `src/screens/<name>/<Name>Page.vue`. It gets `level`, and each `:name` of its
   address, as props. It is made anew for each level and address, so it needs no clearing.

   ```vue
   <script setup lang="ts">
   import { shallowRef } from 'vue'
   import { get, inLevel, post } from '../../api'
   import KeyButton from '../../components/KeyButton.vue'
   import { attempt, changed } from '../../notices'
   import { usePoll } from '../../poll'
   import { visible } from '../../text'
   import { useKept } from '../../visits'

   const props = defineProps<{ level: string }>()
   const found = shallowRef<{ id: string; name: string }[]>([])
   useKept('found', found) // back gives it at once
   const { now } = usePoll<{ artifacts: { id: string; name: string }[] }>({
     ask: (signal) => get(inLevel(props.level, 'artifacts'), { type: 'lake' }, signal),
     got: (answer) => { found.value = answer.artifacts },
     every: () => 5000, // null: only when something changes
   })
   async function star(id: string): Promise<void> {
     const ask = (what: string) => post(inLevel(props.level, 'artifacts', id, what), { tags: ['star'] })
     if (await attempt(() => ask('tag'))) changed('Tagged it star.', () => ask('untag'))
     await now()
   }
   </script>

   <template>
     <section class="page">
       <h1>Artifacts</h1>
       <div v-for="one in found" :key="one.id">
         {{ visible(one.name) }} <KeyButton alike small @press="star(one.id)">Star</KeyButton>
       </div>
     </section>
   </template>
   ```

   A list with filters takes both from the shell, so back gives the reader the same filters,
   rows and place:

   ```ts
   const { filters, filtered, clear, one, typing } = useFilters(['text', 'type'])
   const text = typing('text') // v-model of a text field; one('type') of a ChoiceRow
   const { rows, more, loadOlder } = useList<Row, typeof filters.value>({
     question: () => filters.value,
     ask: (of, before, signal) => get(inLevel(props.level, 'artifacts'), { ...of, before }, signal),
     id: (row) => row.id,
     every: () => 5000,
   })
   ```

   The server answers `{rows, more}`, 50 rows or so at a time. `tests/parts.test.ts` has such a
   screen whole.

2. Give the screen's line in `src/screens.ts` its `pages`, as `RUNS` has them:

   ```ts
   {
     number: 29, label: 'Artifacts', path: 'artifacts',
     about: 'Everything toft keeps, by type, tag and link.',
     pages: [
       { path: 'artifacts', view: ArtifactsPage, title: 'Artifacts' },
       { path: 'artifacts/:id', view: ArtifactPage, title: 'Artifact' },
     ],
   }
   ```

   Its navigation entry is no longer grey, its addresses work, and switching level stays on it.

3. Test it through the whole page: `await open('/l/acme/artifacts', { '/api/levels/acme/artifacts':
   … })` gives a page to read, `click` and `press` keys on, and what the server was asked. An
   error the page throws fails its test.

4. Test it with the server's own answers too, so that its types are true: a null they leave out
   stops the page. Ask for them in `tests/unit/console/test_answers.py`, of data of every kind
   (a run that failed, an artifact that is gone), and write the file again:

   ```sh
   TOFT_WRITE_ANSWERS=1 uv run pytest tests/unit/console/test_answers.py
   ```

   Then give it its type in `console/tests/answers.ts`, which `npm run types` holds it to, and
   show it in `console/tests/answers.test.ts`. The Python test fails in CI once the server
   answers something else.

## What every screen keeps to

- **A button is a `KeyButton`**, and shows its key: `keys="Alt+P"` for one that is there once,
  `alike` for one in every row. ESLint refuses a plain `<button>`. One that can't be pressed yet
  stays, and says why: `unavailable="Not built yet: …"`. The shell has `Alt+1` to `Alt+9` and
  `Alt+0` (the levels), `Alt+←`, `Alt+→`, `Alt+A` (a new tab), `Alt+J` (a page beside), `Ctrl+K`,
  `Ctrl+Shift+Space`, `Alt+T` (try again), `Alt+Z` and `Alt+H` (a notice). A screen takes any other letter with Alt; a key for two things in
  one view is an error the page shows, and `tests/everykey.test.ts` opens every address to find
  one: give a new page its line there. A dialog's keys are its own (`useOwnKeys`).
- **Text that came from the server goes through `visible()`**, in tips and titles too. A name, a
  param or a log line is another program's text. `v-html` and `innerHTML` are refused by ESLint, a
  `style="…"` by the console's Content-Security-Policy: use a class.
- **Nothing to show is an `EmptyState`** that says what to do next. An error is an `ErrorBox`, with
  its hint; that of a poll, and an error of the page itself, the shell shows.
- **A change that can't be undone is asked about first** (`ConfirmBox`: Esc keeps, Enter does). One
  that can is not: its notice has Undo (`changed('…', undo)`).
- **Nothing is fetched from another site**: no CDN, font or image. A new package needs a reason, an
  exact version, and no install script.
