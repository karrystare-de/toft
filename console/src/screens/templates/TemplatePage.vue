<script setup lang="ts">
// One template, on screen 14: its text, its fields, what a new document of it is like, and its
// versions. What is typed is its draft until Save, which changes no document that is there.
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeptBox from '../../components/KeptBox.vue'
import KeptLine from '../../components/KeptLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import SaidWords from '../../components/SaidWords.vue'
import WarningList from '../../components/WarningList.vue'
import { focusIfLost } from '../../focus'
import { labelOf, notActive, pageIn } from '../../levels'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { useVisit } from '../artifacts/visit'
import MadeFrom from '../use/MadeFrom.vue'
import NewOne from './NewOne.vue'
import { type Change, unknownIn, unnamedIn } from './rules'
import { bare, capital, documentOf, many } from './shapes'
import TemplateFields from './TemplateFields.vue'
import TemplateText from './TemplateText.vue'
import TemplateVersions from './TemplateVersions.vue'
import { useCopying } from './using'
import { isSameField, type Own, useWorking } from './working'

const props = defineProps<{ level: string; name: string }>()
const router = useRouter()
const here = computed(() => visible(labelOf(props.level)))
const working = useWorking(props.level, props.name)
const page = computed(() => working.page)
const called = computed(() => visible(page.value ? bare(page.value.name) : bare(props.name).replaceAll('-', ' ')))
useTitle(() => `${capital(called.value)} template`)
useVisit(props.level, () => page.value?.id)
const text = computed({ get: () => working.now.text, set: (now) => { working.type({ ...working.now, text: now }) } })

const line = computed(() => {
  const one = page.value
  if (!one) return ''
  const about = `${visible(one.about)} `
  if (one.documents === null) return about
  return about + (one.documents ? `${many(one.documents, documentOf(one))} in ${here.value} ${one.documents === 1 ? 'was made before; it stays as it is' : 'were made before; they stay as they are'}.` : `None is made in ${here.value} yet.`)
})

// -- saving -----------------------------------------------------------------------------------

const [textBox, saveButton] = [useTemplateRef('textBox'), useTemplateRef('saveButton')]
/** Whether Save was pressed with a text that can't be one: its box stays until the text is mended. */
const tried = ref(false)
const problem = computed((): { said: string; how: string; does: string | null; fix: Change | null } | null => {
  const unknown = unknownIn(working.now.text)
  if (unknown) {
    return {
      said: `Line ${unknown.line}: “${visible(unknown.word)}” is no fill-in. Nothing was saved.`,
      how: `${unknown.near ? `Did you mean ${unknown.near}? ` : ''}The fill-ins are date, title and initiative. To have the braces as text, put a backslash before them: \\{{…}}.`,
      does: unknown.near && `Write ${unknown.near} there`, fix: unknown.fix,
    }
  }
  const unnamed = unnamedIn(working.now.text)
  return unnamed && { said: `Line ${unnamed.line}: this section has no name. Nothing was saved.`, how: 'Type its name after the #, or take the line out.', does: 'Take the line out', fix: unnamed.fix }
})
watch(problem, (now) => { if (!now) tried.value = false })
const cannotSave = computed(() => working.fixed ?? working.making ?? (working.meanwhile ? 'Another one is used since you began: read it, then save yours over it' : working.isTyped ? null : 'Nothing to save'))
/** The fields of the one that is used now that a save over it takes out, and those it has otherwise. */
const over = computed(() => {
  const [theirs, mine] = [working.saved.own, working.now.own]
  const ofMine = (name: string) => mine.find((one) => one.name === name)
  return {
    theirs, gone: theirs.filter(({ name }) => !ofMine(name)),
    others: theirs.filter((one) => { const its = ofMine(one.name); return its && !isSameField(its, one) }),
  }
})
const namesOf = (fields: readonly Own[]) => `${fields.length === 1 ? 'field' : 'fields'} ${fields.map(({ name }) => visible(name)).join(' and ')}`
const saidOf = ({ name, choices, default: starts, help }: Own) => visible([`${name}: ${choices.join(', ')}`, `starts as ${starts}`, help].filter(Boolean).join(' · '))
async function save(over?: number): Promise<void> {
  tried.value = !!problem.value
  if (!tried.value) await working.save(over ?? Number(working.draft.text?.was.after ?? working.version))
}
function mend(): void {
  const { fix } = problem.value ?? {}
  if (fix) textBox.value?.put(fix)
}
const toSave = () => focusIfLost(saveButton.value)
function closeWarnings(): void {
  working.close()
  void nextTick(toSave)
}
async function drop(): Promise<void> {
  if (await working.draft.discard()) toSave()
}
async function reset(): Promise<void> {
  await working.reset()
  toSave()
}

// -- personal's, in a tenant ------------------------------------------------------------------

const { use, cannot, making: copying } = useCopying(() => props.level, () => working.reload())
async function useHere(): Promise<void> {
  const one = page.value
  if (one?.id && await use(one.id, one.name)) await router.push(pageIn(props.level, 'templates', bare(one.name)))
}
</script>

<template>
  <section class="page">
    <div class="crumbs"><RouterLink :to="pageIn(level, 'templates')">Templates</RouterLink><span>›</span><span>{{ capital(called) }}</span></div>
    <EmptyState v-if="working.failure?.code === 'TEMPLATE_UNKNOWN'" title="There is no template of that name">
      <span><SaidWords :text="working.failure.hint ?? ''" /></span>
      <RouterLink class="button" :to="pageIn(level, 'templates')">See the templates of {{ here }}</RouterLink>
    </EmptyState>
    <ErrorBox v-else-if="working.failure" :issue="working.failure" />
    <template v-if="page">
      <div v-if="working.isTheirs" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ here }}.</b> Its sections and fields change in Personal. Use here copies it into {{ here }}, where you can change the copy.<template v-if="page.here"> {{ here }} has {{ page.here.is_copy ? 'a copy of it' : 'its own' }} already: <RouterLink :to="pageIn(level, 'templates', bare(page.name))">open that one</RouterLink>.</template></span>
        <KeyButton act="useHere" look="main" :unavailable="cannot(page.here) ?? copying" @press="useHere">Use here</KeyButton>
      </div>
      <div class="row top">
        <div class="grow">
          <div class="row tight">
            <LevelDot :personal="working.isTheirs || level === 'personal'" :read-only="working.isTheirs" />
            <h1>{{ capital(called) }}</h1>
            <span class="pill is-quiet">template</span>
            <span v-if="page.own" class="pill template-own">{{ working.isTheirs ? 'Personal' : here }}’s own</span><span v-else class="pill is-quiet">built in</span>
            <span v-if="working.isTyped" class="pill template-unsaved">not saved</span>
          </div>
          <div class="muted">{{ line }}</div>
        </div>
        <template v-if="!working.isTheirs">
          <KeyButton v-if="working.isTyped" act="discard" :unavailable="working.fixed ?? working.making" @press="drop">Drop the changes</KeyButton>
          <KeyButton v-if="page.own" act="reset" :unavailable="working.fixed ?? (working.isTyped ? 'Save or drop what you typed first' : working.making)" @press="reset">Back to the built-in one</KeyButton>
          <KeyButton ref="saveButton" act="keepVersion" look="main" :unavailable="cannotSave" @press="save()">Save<span class="hidden"> the template</span></KeyButton>
        </template>
      </div>
      <p v-if="notActive(level) && !working.isTheirs" class="muted">{{ notActive(level) }}: its templates can be looked at, and not changed.</p>
      <KeptBox v-if="working.draft.keeper" :keeper="working.draft.keeper" what="This template" :name="working.draft.called()" :fixed="working.fixed" among @gone="toSave">
        <template #default="{ text: other }"><pre class="template-now">{{ visible(String(other.texts.text ?? other.was.text ?? '')) }}</pre></template>
      </KeptBox>
      <div v-if="working.meanwhile" class="error" role="alert">
        <div class="error-said"><b>The template was changed since you began.</b> {{ page.own ? `Version ${page.version} is used now.` : 'The built-in one is used now.' }} What you typed is not saved, and is still here.</div>
        <div v-if="over.gone.length">Yours has not its {{ namesOf(over.gone) }}: a save over it takes {{ over.gone.length === 1 ? 'that' : 'them' }} out.</div>
        <div v-if="over.others.length">Its {{ namesOf(over.others) }} {{ over.others.length === 1 ? 'is another one' : 'are others' }} than yours.</div>
        <details>
          <summary>What it says now</summary><pre class="template-now">{{ visible(page.text) }}</pre>
          <template v-if="over.gone.length || over.others.length"><div class="muted small">Its fields</div><ul><li v-for="field in over.theirs" :key="field.name">{{ saidOf(field) }}</li></ul></template>
        </details>
        <div class="row"><KeyButton act="mine" :unavailable="working.fixed ?? working.making" @press="save(working.version)">Save mine over it</KeyButton></div>
      </div>
      <div v-else-if="tried && problem" class="error" role="alert">
        <div class="error-said">{{ problem.said }}</div>
        <div class="fix"><b>How to fix:</b> {{ problem.how }}</div>
        <div v-if="problem.does" class="row"><KeyButton act="yes" @press="mend">{{ problem.does }}</KeyButton></div>
      </div>
      <ErrorBox v-if="working.refused" :issue="working.refused" />
      <div v-if="working.warnings.length" class="template-besides" role="alert">
        <WarningList :warnings="working.warnings" />
        <KeyButton alike small @press="closeWarnings">Close<span class="hidden"> what the save said</span></KeyButton>
      </div>
      <div class="template-side">
        <div class="stack">
          <TemplateText ref="textBox" v-model="text" :working="working" :name="called" />
          <p v-if="working.draft.keeper && working.draft.text" class="muted small"><KeptLine :state="working.draft.keeper.state" /> New ones start from the saved one until you save.</p>
        </div>
        <div class="stack">
          <NewOne :level="level" :kind="page.kind" :text="working.now.text" :fields="[...page.fields.filter(({ own }) => !own), ...working.now.own]" />
          <TemplateFields :working="working" />
          <TemplateVersions :working="working" />
          <section class="card" aria-label="Details">
            <h2>Details</h2>
            <dl>
              <dt>Level</dt><dd>{{ working.isTheirs ? 'Personal' : here }}</dd>
              <dt>Whose</dt><dd>{{ page.own ? `${working.isTheirs ? 'Personal' : here}’s own, version ${page.version}` : 'built in' }}</dd>
              <dt>Built in, it has</dt><dd>{{ visible(page.builtin_sections.join(' · ')) }}</dd>
            </dl>
            <MadeFrom v-if="page.id && !working.isTheirs" :id="page.id" :level="level" />
          </section>
        </div>
      </div>
    </template>
    <p v-else-if="!working.failure" class="muted">Asking for the template…</p>
  </section>
</template>
