<script setup lang="ts">
// Screen 17: a new design. Its template is picked by what it brings: its sections, its diagrams and
// its review checklist. It may start from a document that is there, an idea say (`?from=ID`).
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { type Failure, failureOf, get, inLevel, post, warningsIn } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import StagePill from '../../components/StagePill.vue'
import { useKey } from '../../keys'
import { toText } from '../../letters'
import { labelOf, notActive, pageIn } from '../../levels'
import { changed, tellFailure } from '../../notices'
import type { Told } from '../../undos'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useUnsent } from '../../unsent'
import { openIn } from '../artifacts/address'
import { unmake } from '../documents/changes'
import { madeNow } from '../documents/fresh'
import { type Document, type Found, type Line, titleOf } from '../documents/shapes'
import { saidOf as saidOfInitiative, useInitiatives } from './initiatives'
import { aOf, byTopic, many, ofDesigns, type Template, type Templates } from './shapes'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const [route, router] = [useRoute(), useRouter()]

const templates = shallowRef<Template[]>([])
usePoll<Templates>({
  ask: (signal) => get(inLevel(props.level, 'designs', 'templates'), {}, signal),
  got: (answer) => { templates.value = ofDesigns(answer) },
  every: () => null,
})
const picked = ref('')
const template = computed(() => templates.value.find((one) => one.name === picked.value) ?? templates.value[0])
const countsOf = (one: Template) => `${many(one.sections.length, 'section')} · ${many(one.checklist.length, 'checklist line')}`
const cards = useTemplateRef('cards')
useKey(() => 'template', () => cards.value?.querySelector<HTMLElement>('input:checked')?.focus(), { does: () => 'To the templates' })

type Start = Pick<Line, 'id' | 'title' | 'kind' | 'level'>
/** What it can start from: the ideas and the research, those changed last first. */
const starts = shallowRef<Start[]>([])
const START_KINDS = ['idea', 'research']
usePoll({
  ask: async (signal) => await Promise.all(START_KINDS.map((kind) => get<Found>(inLevel(props.level, 'documents'), { kind, limit: 50 }, signal))),
  got: (answers) => { starts.value = answers.flatMap(({ documents }) => documents) },
  every: () => null,
})
/** The one the address names: any document. */
const given = typeof route.query.from === 'string' ? route.query.from : ''
const from = ref(given)
const named = shallowRef<Start | null>(null)
const { failure: notThere } = usePoll<Document | null>({
  ask: async (signal) => (given ? await get<Document>(inLevel(props.level, 'documents', given), {}, signal) : null),
  got: (answer) => { named.value = answer },
  every: () => null,
  own: 'failure',
})
const offered = computed(() => {
  const all = [...(named.value ? [named.value] : []), ...starts.value]
  return all.filter(({ id }, at) => all.findIndex((one) => one.id === id) === at)
})
const start = computed(() => offered.value.find(({ id }) => id === from.value))
const saidOf = (one: Start) => `${visible(titleOf(one))} · ${visible(one.kind)}${one.level === 'personal' && props.level !== 'personal' ? ' · Personal' : ''}`

const offers = useInitiatives(() => props.level, () => null)
/** Those of the level that go on: one of personal's takes nothing of a tenant's. */
const initiatives = computed(() => (offers.value ?? []).filter(({ level, status }) => (props.level === 'personal' || level !== 'personal') && ['active', 'paused'].includes(status)))
const initiative = ref('')

const { text: title, taken: isMade } = useUnsent('its title')
const titleBox = useTemplateRef('titleBox')
useKey(() => 'title', () => titleBox.value?.focus(), { does: () => 'To its title' })
const making = ref(false)
const refused = shallowRef<Failure | null>(null)
/** The document that has the title already. */
const taken = shallowRef<Line | null>(null)
let left = false
onBeforeUnmount(() => { left = true })

const cannot = computed(() => {
  if (making.value) return 'It is being made'
  if (!template.value) return 'Its templates are not there yet'
  if (from.value && !start.value) return notThere.value ? 'What it is to start from is not here: pick another, or nothing' : 'Asking for what it starts from'
  return notActive(props.level) ?? (title.value.trim() ? null : 'Give it a title first')
})
async function make(): Promise<void> {
  if (cannot.value || !template.value) return
  making.value = true
  refused.value = taken.value = null
  const { level } = props
  const notMade = toText()
  const into = initiatives.value.find(({ id }) => id === initiative.value)
  const asked = { title: title.value.trim(), template: template.value.name, ...(start.value ? { derived_from: start.value.id } : {}) }
  try {
    const made = await post<{ id: string; title: string } & Told>(inLevel(level, 'documents', 'new'), asked)
    isMade(asked.title)
    // what goes wrong from here is said beside that
    let runs = made.runs_made ?? []
    const notIn = into && await post<Told>(inLevel(level, 'initiatives', into.id, 'link'), { things: [made.id] }).then(({ runs_made }) => { runs = [...runs, ...runs_made ?? []]; return null }, failureOf)
    const besides = notIn ? [{ ...notIn, message: `It is not in “${into.name}”: ${notIn.message}` }] : []
    const open = () => { madeNow(made.id); return router.push(pageIn(level, 'design', made.id)) }
    const undo = unmake({ runs_made: runs }, level, made.id)
    const act = left ? { label: 'Open it', run: open } : undefined // nobody is taken away from where they went
    if (!act) await open()
    const where = into && !notIn ? `, in “${into.name}” (docs.new, work.initiative_link).` : ' (docs.new).'
    changed(`Made “${made.title}”, ${aOf(asked.template)} design${where}`, undo, { act, warnings: [...warningsIn(made), ...besides] })
  } catch (error) {
    notMade()
    const failure = failureOf(error)
    if (left) {
      tellFailure({ code: failure.code, message: `“${asked.title}” was not made: ${failure.message}`, hint: failure.hint })
      return
    }
    refused.value = failure
    if (failure.code === 'DOCUMENT_EXISTS') await findTaken(level, asked.title)
  } finally {
    making.value = false
  }
}
/** Which one has the title: a link to it helps, and it is no matter when it can't be found. */
async function findTaken(level: string, said: string): Promise<void> {
  const { documents } = await get<Found>(inLevel(level, 'documents'), { title: said, status: 'all', limit: 50 }).catch(() => ({ documents: [] as Line[] }))
  taken.value = documents.find((one) => one.level !== 'personal' || level === 'personal' ? titleOf(one).toLowerCase() === said.toLowerCase() : false) ?? null
}
</script>

<template>
  <section class="page">
    <div class="crumbs"><RouterLink :to="pageIn(level, 'designs')">Design library</RouterLink><span>›</span><span>New design</span></div>
    <div>
      <h1>New design</h1>
      <div class="muted">Pick a template, look at what it brings, then name the design.</div>
    </div>
    <div v-if="template" class="new-design">
      <div ref="cards" class="template-cards" role="radiogroup" aria-label="Template">
        <div class="choices-name bare"><span>Template</span><KeyHint act="template" /></div>
        <label v-for="one in templates" :key="one.name" class="template-card">
          <input type="radio" name="template" :value="one.name" :checked="one === template" @change="picked = one.name">
          <span><b>{{ visible(one.name) }}</b><span>{{ visible(one.about) }}</span><span class="muted small">{{ countsOf(one) }}</span></span>
        </label>
      </div>
      <section class="card template-preview" aria-label="What it brings">
        <div class="row"><h2 class="grow">Preview: {{ visible(template.name) }}</h2><span class="muted small">{{ countsOf(template) }}</span></div>
        <ol class="template-sections">
          <li v-for="section in template.sections" :key="section.title"><b>{{ visible(section.title) }}</b><span class="muted small">{{ visible(section.about) }}</span></li>
        </ol>
        <div v-if="template.diagrams.length" class="row"><span class="muted small">Diagrams, drawn from Mermaid text:</span><span v-for="diagram in template.diagrams" :key="diagram" class="chip">{{ visible(diagram) }}</span></div>
        <h2>Review checklist</h2>
        <div class="template-checklist">
          <div v-for="[topic, lines] in byTopic(template.checklist)" :key="topic">
            <b>{{ visible(topic) }}</b>
            <ul><li v-for="line in lines" :key="line.text">{{ visible(line.text) }}</li></ul>
          </div>
        </div>
      </section>
      <section class="card name-it" aria-label="Name it">
        <h2>Name it</h2>
        <label class="design-field"><span class="row">Title <KeyHint act="title" /></span><input ref="titleBox" v-model="title" type="text" class="line" aria-label="Title" maxlength="200" autocomplete="one-time-code" form="nowhere"></label>
        <ErrorBox v-if="refused" :issue="refused">
          <RouterLink v-if="taken" class="button small" :to="openIn(level, { ...taken, type: 'document' })">Open “{{ visible(titleOf(taken)) }}”</RouterLink>
        </ErrorBox>
        <label class="design-field">Start from (optional)
          <select v-model="from" aria-label="Start from">
            <option value="">Nothing: an empty design</option>
            <option v-if="from && !start" :value="from">{{ notThere ? 'Not here any more' : '…' }}</option>
            <option v-for="one in offered" :key="one.id" :value="one.id">{{ saidOf(one) }}</option>
          </select>
          <span class="muted small">{{ start ? 'It gets the link derived_from to that one, and what that one says first under Context.' : 'An idea or research, of those changed last.' }}</span>
        </label>
        <ErrorBox v-if="from && notThere" :issue="notThere" />
        <label v-if="initiatives.length" class="design-field">Initiative (optional)
          <select v-model="initiative" aria-label="Initiative">
            <option value="">None</option>
            <option v-for="one in initiatives" :key="one.id" :value="one.id">{{ saidOfInitiative(one, false) }}</option>
          </select>
        </label>
        <div class="row">
          <span class="muted small">Level</span><LevelDot :personal="level === 'personal'" /><span>{{ name }}</span>
          <span class="muted small">Stage</span><StagePill stage="captured" />
        </div>
        <span v-if="level !== 'personal'" class="muted small">To have it in every tenant, make it in <RouterLink :to="pageIn('personal', 'designs', 'new')">Personal</RouterLink>.</span>
        <KeyButton act="doIt" look="main" :unavailable="cannot" @press="make">Create and open</KeyButton>
      </section>
    </div>
    <p v-else class="muted">Asking for the templates…</p>
  </section>
</template>
