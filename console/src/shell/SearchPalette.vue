<script setup lang="ts">
// Ctrl+K: any artifact by part of its name, any document by its text, any operation, any screen, any
// level, from the keyboard alone.
// In Global it says how many match in each level, never which.
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { countMatches, useAcross } from '../across'
import { ACTS } from '../acts'
import { type Failure, failureOf, get, inLevel, once, post } from '../api'
import ErrorBox from '../components/ErrorBox.vue'
import KeyButton from '../components/KeyButton.vue'
import KeyHint from '../components/KeyHint.vue'
import MarkedText from '../components/MarkedText.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import WarningList from '../components/WarningList.vue'
import { levelsLike, screensLike, type Way } from '../goto'
import { useKey, useOwnKeys, usePartKeys } from '../keys'
import { labelOf, pageIn, start } from '../levels'
import { lookingFor, type Place } from '../looking'
import { marked, type Piece, piecesOf, wordsOf } from '../marks'
import { closeBox, openOver } from '../modal'
import { usePicker } from '../picker'
import { usePoll } from '../poll'
import { visible } from '../text'
import { hasPage, openIn, opensInPersonal } from '../screens/artifacts/address'
import type { Hits, Saved } from '../screens/artifacts/shapes'
import { placeOfView } from '../screens/artifacts/views'
import { askOperations, lookedFor, matching, onlyOperations, type Operation } from '../screens/search/operations'

const props = defineProps<{ level: string | null }>()
type Where = 'here' | 'tab' | 'beside'
const emit = defineEmits<{ close: []; keys: []; open: [place: Place, where: Where] }>()

const PAUSE = 80 // ms without typing, before the artifacts are asked for
const MOST = 8 // artifacts, and operations beside them
/** One with no `to` is the sheet of keys. `used`: an artifact whose page does not say itself that it was
 * opened, by its id. */
interface Pick extends Omit<Way, 'to'> { under?: Piece[]; to?: Place; used?: string }
interface Group { name: string; picks: Pick[]; old?: boolean }

useOwnKeys(true)
const box = useTemplateRef('box')
const field = useTemplateRef('field')
const before = document.activeElement // it has the focus again when nothing is picked
let picked = false
onMounted(() => {
  openOver(box.value)
  field.value?.focus()
})
onBeforeUnmount(() => {
  closeBox(box.value)
  if (!picked && before instanceof HTMLElement && before.isConnected) before.focus()
})

const typed = ref('')
const looked = computed(() => lookedFor(typed.value))
const words = computed(() => wordsOf(looked.value))
/** The text the artifacts are asked for; '' for none. */
const wanted = computed(() => (props.level === null || onlyOperations(typed.value) ? '' : looked.value))

const saved = shallowRef<Saved>({ views: [], pins: [], recent: [] })
const operations = shallowRef<Operation[]>([])
const listed = ref(props.level === null) // in Global there is nothing to ask for
const { failure: notListed, warnings: listWarnings } = usePoll({
  ask: (signal) => props.level === null ? Promise.resolve(null) : Promise.all([
    get<Saved>(inLevel(props.level, 'views'), {}, signal), askOperations(props.level, signal),
  ]),
  got: (answer) => {
    if (answer) [saved.value, operations.value] = answer
    listed.value = true
  },
  every: () => null,
  own: 'all',
})

// what is typed is asked for after a pause; an answer to an earlier text is dropped (usePoll)
const asked = ref('')
let pause: number | undefined
watch(wanted, (text) => {
  clearTimeout(pause)
  if (text) pause = window.setTimeout(() => { asked.value = text }, PAUSE)
  else asked.value = ''
})
onBeforeUnmount(() => clearTimeout(pause))
const found = shallowRef<{ of: string; hits: Hits['artifacts']; failure?: Failure }>({ of: '', hits: [] })
const { warnings: foundWarnings } = usePoll({
  ask: async (signal) => {
    const of = asked.value
    if (!of) return { of, hits: [] }
    try {
      const { artifacts } = await get<Hits>(inLevel(props.level ?? '', 'search'), { text: of, part: true, limit: MOST }, signal)
      return { of, hits: artifacts }
    } catch (error) {
      return { of, hits: [], failure: failureOf(error) }
    }
  },
  got: (answer) => { found.value = answer },
  every: () => null,
  key: () => asked.value,
  own: 'all',
})
/** Whether what is shown of the artifacts is of an earlier text. */
const old = computed(() => !!wanted.value && found.value.of !== wanted.value)
/** Whether something is still to come. Nothing is marked by itself before all is there: what
 * comes first in the list is what Enter opens, and an artifact may come above what is shown. */
const waiting = computed(() => old.value || !(listed.value || notListed.value))
const warnings = computed(() => once([...listWarnings.value, ...foundWarnings.value]))
const failure = computed(() => (old.value ? null : found.value.failure) ?? notListed.value)

// Global: how many match in each level
const counts = useAcross(
  (level, signal) => countMatches(level, looked.value, signal),
  () => (props.level === null && looked.value && !onlyOperations(typed.value) ? looked.value : null), 3 * PAUSE,
)

/** What a person may type who looks for the sheet of keys. */
const KEYS_LIKE = 'keys of this page, keyboard, shortcuts, help, f1'
const plain = (text: string): Piece[] => [{ text, hit: false }]
const artifactPick = (group: string, one: { id: string; name: string; type: string; status: string; kind: string | null }): Pick => ({
  key: `${group} ${one.id}`, label: marked(one.name, words.value),
  hint: [one.kind ?? one.type, one.status === 'active' ? '' : one.status, opensInPersonal(props.level, one) ? 'opens in Personal' : ''].filter(Boolean).join(' · '),
  to: openIn(props.level, one), used: hasPage(one) && one.type !== 'document' ? one.id : undefined,
})
const operationPick = ({ name, help, in: runsIn }: Operation): Pick => ({
  key: `operation ${name}`, label: marked(name, words.value), under: marked(help, words.value),
  hint: runsIn === 'runtime' ? 'starts a job' : 'operation', to: pageIn(props.level, 'commands', name),
})

const screens = computed(() => screensLike(onlyOperations(typed.value) ? '' : looked.value, props.level))
const groups = computed<Group[]>(() => {
  const all: Group[] = [{ name: 'Go to', picks: screens.value.first }]
  const { level } = props
  if (level !== null && !looked.value && !onlyOperations(typed.value)) {
    const { views, pins, recent } = saved.value
    all.push({
      name: 'Pinned',
      picks: [
        ...views.filter((view) => view.pinned).map((view) => ({
          key: `view ${view.name}`, label: plain(view.name), hint: 'saved view',
          to: placeOfView(view, level),
        })),
        ...pins.map((one) => artifactPick('pin', one)),
      ],
    })
    all.push({ name: 'Recent', picks: recent.slice(0, MOST).map((one) => artifactPick('recent', one)) })
  }
  if (wanted.value) {
    all.push({
      name: 'Artifacts', old: old.value,
      picks: found.value.hits.map((hit) => {
        const pick = artifactPick('artifact', hit)
        const under = piecesOf(hit.snippet)
        const said = under.map(({ text }) => text).join('')
        return {
          ...pick,
          under: said === hit.name || `personal:${said}` === hit.name ? undefined : under,
        }
      }),
    })
  }
  if (level === null) {
    all.push({
      name: 'Levels',
      picks: (start.value?.levels ?? []).map(({ name }) => ({
        key: `level ${name}`, label: plain(labelOf(name)), hint: looked.value ? (counts.value[name] ?? '…') : 'level',
        to: looked.value && !onlyOperations(typed.value)
          ? lookingFor(pageIn(name, 'search'), looked.value)
          : pageIn(name, 'artifacts'),
      })),
    })
  } else if (looked.value || onlyOperations(typed.value)) {
    const some = matching(operations.value, words.value)
    all.push({ name: 'Operations', picks: (onlyOperations(typed.value) ? some : some.slice(0, MOST)).map(operationPick) })
  }
  if (looked.value && !onlyOperations(typed.value)) {
    all.push({ name: 'Another level', picks: levelsLike(words.value, level) })
    all.push({ name: 'Screens', picks: screens.value.others })
    if (words.value.every((word) => KEYS_LIKE.includes(word))) {
      all.push({ name: 'Do it', picks: [{ key: 'keys', label: marked('Keys of this page', words.value), hint: ACTS.keys }] })
    }
  }
  return all.filter(({ name, picks }) => picks.length || (name === 'Artifacts' && old.value))
})
const picks = computed(() => groups.value.flatMap((group) => (group.old ? [] : group.picks)))
// nothing comes above a screen that starts with what is typed, so that one needs no waiting for
const { id, chosen, active, optionId, move } = usePicker(() => picks.value, () => !waiting.value || !!screens.value.first.length)

/** Enter was pressed before all was there: the first opens once it is. */
const toOpen = ref<Where | null>(null)
watch(typed, () => { chosen.value = null })
watch([typed, chosen], () => { toOpen.value = null })
watch(waiting, (still) => {
  const where = toOpen.value
  toOpen.value = null
  if (!still && where && !failure.value) open(where)
})
function open(where: Where, pick = active.value): void {
  if (pick) {
    if (!pick.to) return emit('keys')
    picked = true
    if (pick.used) post(inLevel(props.level ?? '', 'artifacts', pick.used, 'visit')).catch(() => undefined) // it is among the recent ones then
    emit('open', pick.to, where)
  } else if (waiting.value) {
    clearTimeout(pause)
    asked.value = wanted.value
    toOpen.value = where
  }
}
useKey(() => 'open', () => open('here'), { does: () => 'Open it' })
useKey(() => 'openInTab', () => open('tab'), { does: () => 'Open it in a tab' })
useKey(() => 'openBeside', () => open('beside'), { does: () => 'Open it beside' })
useKey(() => 'search', () => emit('close'), { does: () => 'Close' })
usePartKeys({
  name: 'In the list', at: () => field.value, later: 'The arrows walk the list from the field.',
  lines: () => [['Walk the list', 'ArrowUp | ArrowDown'], ...(props.level === null ? [] : [['Operations only', '>'] as const])],
})
function openAt(event: MouseEvent, pick: Pick): void {
  chosen.value = pick.key
  open(event.ctrlKey || event.metaKey ? 'tab' : event.altKey ? 'beside' : 'here', pick)
}
const all = computed(() => lookingFor(pageIn(props.level, 'search'), typed.value.trim()))
function openAll(): void {
  picked = true
  emit('open', all.value, 'here')
}

const said = computed(() => {
  if (toOpen.value) return 'Looking… The first one opens'
  if (waiting.value) return 'Looking…'
  const { length } = picks.value
  return length ? `${length} to pick from` : 'Nothing matches'
})
</script>

<template>
  <dialog
    ref="box" class="palette" aria-label="Search and commands" @cancel.prevent="emit('close')"
    @click.self="emit('close')"
  >
    <div class="palette-field">
      <ShapeIcon shape="search" />
      <input
        ref="field" v-model="typed" type="search" role="combobox" aria-label="Search and commands" aria-expanded="true"
        aria-autocomplete="list" :aria-controls="`${id}-list`" :aria-activedescendant="optionId(active)" maxlength="500"
        autocomplete="one-time-code" form="nowhere" spellcheck="false"
        :placeholder="level === null ? 'Count what matches in each level, or go to a screen' : 'Open anything by part of its name, a document by its text, or type an operation'"
        @keydown.down.exact.prevent="move(1)" @keydown.up.exact.prevent="move(-1)"
      >
      <KeyButton act="cancel" small @press="emit('close')">Close</KeyButton>
    </div>
    <div :id="`${id}-list`" class="palette-list" role="listbox" aria-label="What there is to open" :aria-busy="waiting">
      <div v-for="(group, place) in groups" :key="group.name" role="group" :aria-labelledby="`${id}-group-${place}`">
        <div :id="`${id}-group-${place}`" class="palette-group">{{ group.name }}<span v-if="group.old && group.picks.length">: looking…</span></div>
        <div
          v-for="pick in group.picks" :id="optionId(pick)" :key="pick.key" class="palette-pick" :class="{ 'is-old': group.old }" role="option"
          :aria-selected="pick === active" @click="openAt($event, pick)"
        >
          <span class="palette-label"><MarkedText :pieces="pick.label" /><span v-if="pick.under" class="palette-under"><MarkedText :pieces="pick.under" /></span></span>
          <span class="palette-hint">{{ visible(pick.hint) }}</span>
        </div>
        <p v-if="!group.picks.length" class="palette-none">Looking…</p>
      </div>
      <p v-if="!failure && !picks.length && !looked" class="palette-none">
        Nothing is pinned here, and no artifact was opened yet. Type part of a name, words of a
        document, or
        <KeyHint keys=">" /> for the operations.
      </p>
      <p v-else-if="!failure && !picks.length && !waiting" class="palette-none">
        Nothing matches “{{ visible(looked) }}”. Try part of a name, a tag, a word of a document, or an operation such as artifacts.link.
      </p>
    </div>
    <div v-if="failure || warnings.length" class="palette-besides">
      <ErrorBox v-if="failure" :issue="failure" />
      <WarningList :warnings="warnings" />
    </div>
    <div class="palette-foot">
      <span><KeyHint keys="ArrowUp" /> <KeyHint keys="ArrowDown" /> move</span>
      <span><KeyHint act="open" /> {{ toOpen ? 'opens the first once it is there' : 'open' }}</span>
      <span><KeyHint act="openInTab" /> in a tab</span>
      <span><KeyHint act="openBeside" /> beside</span>
      <span v-if="level !== null"><KeyHint keys=">" /> operations only</span>
      <KeyButton v-if="level !== null && looked" act="allResults" small @press="openAll">All results</KeyButton>
    </div>
    <span class="hidden" role="status">{{ said }}</span>
  </dialog>
</template>
