<script setup lang="ts">
// Screen 14: what each kind of document starts with in a level, its own templates and the built-in
// ones, those of what is made most first; in a tenant personal's own too, to read and to copy.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import PageTitle from '../../components/PageTitle.vue'
import { labelOf, notActive, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { many, number, visible } from '../../text'
import { useKept } from '../../visits'
import { bare, capital, type Line, type Templates } from './shapes'
import { useCopying } from './using'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const found = shallowRef<Templates | null>(null)
useKept('templates', found)
const { failure, now } = usePoll<Templates>({
  ask: (signal) => get(inLevel(props.level, 'templates'), {}, signal),
  got: (answer) => { found.value = answer },
  every: () => 15_000,
})
const { use, cannot, makingOf } = useCopying(() => props.level, now)
const ours = computed(() => found.value?.templates ?? [])
const says = computed(() => {
  const own = ours.value.filter((one) => one.own).length
  return own ? `${own} of ${ours.value.length} ${own === 1 ? 'is' : 'are'} ${name.value}’s own; the rest are built in.` : `All ${ours.value.length} are built in.`
})
const addressOf = (one: Line) => pageIn(props.level, 'templates', one.name)
const startsOf = ({ sections }: Line) => sections.map(({ title }) => visible(title)).join(' · ')
const FILLED: Record<string, string> = { date: 'the date', title: 'the title', initiative: 'the initiative' }
function besides({ fields, fill_ins: fillIns }: Line): string {
  const [last, ...others] = fillIns.map((one) => FILLED[one] ?? one).reverse()
  return [
    fields.length && `${fields.length === 1 ? 'field' : 'fields'}: ${fields.map((one) => visible(one.name)).join(', ')}`,
    last && `fills in ${others.length ? `${others.reverse().join(', ')} and ` : ''}${last}`,
  ].filter(Boolean).join(' · ')
}
</script>

<template>
  <section class="page">
    <div>
      <PageTitle>Templates</PageTitle>
      <div class="muted">What each kind of document starts with in {{ name }}, the ones you make most first.{{ found ? ` ${says}` : '' }}</div>
    </div>
    <div v-if="notActive(level)" class="muted">{{ notActive(level) }}: its templates can be looked at, and not changed.</div>
    <div v-if="ours.length" class="scroll">
      <table class="template-list" aria-label="Templates">
        <thead><tr><th v-for="head in ['Kind', 'A new one starts with', 'Whose', 'Documents']" :key="head" scope="col">{{ head }}</th></tr></thead>
        <tbody data-rows="templates">
          <tr v-for="one in ours" :key="one.name" :data-row="one.name">
            <td><RouterLink class="strong" :to="addressOf(one)">{{ visible(capital(one.name)) }}</RouterLink><div class="muted small">{{ visible(one.about) }}</div></td>
            <td>{{ startsOf(one) || 'no section' }}<div v-if="besides(one)" class="muted small">{{ besides(one) }}</div></td>
            <td><span class="row tight"><span v-if="one.own" class="pill template-own">{{ name }}’s own</span><span v-else class="muted">built in</span><span v-if="one.draft" class="pill template-unsaved">not saved</span></span></td>
            <td>{{ one.documents ? number(one.documents) : '' }}<span v-if="!one.documents" class="muted">none yet</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!failure" class="muted">Asking for the templates of {{ name }}…</p>
    <template v-if="found?.personal.length">
      <div><h2>Personal’s own</h2><div class="muted small">Read-only here. Use one here to have a copy that you can change.</div></div>
      <div class="scroll">
        <table class="template-list" aria-label="Personal’s own templates">
          <thead><tr><th v-for="head in ['Kind', 'A new one starts with', 'Whose', 'Use here']" :key="head" scope="col">{{ head }}</th></tr></thead>
          <tbody data-rows="personals">
            <tr v-for="one in found.personal" :key="one.name" :data-row="one.name">
              <td><LevelDot personal /> <RouterLink class="strong" :to="addressOf(one)">{{ visible(capital(bare(one.name))) }}</RouterLink></td>
              <td>{{ startsOf(one) || 'no section' }}<div v-if="besides(one)" class="muted small">{{ besides(one) }}</div></td>
              <td><span class="muted">Personal’s own</span></td>
              <td><span v-if="one.here?.is_copy" class="muted">copied here</span><KeyButton v-else alike small :unavailable="cannot(one.here) ?? makingOf(one.id ?? '')" @press="use(one.id ?? '', one.name)">Use here<span class="hidden">: {{ visible(bare(one.name)) }}</span></KeyButton></td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
    <p v-if="found" class="muted small">A template is what a new document of its kind starts with. Changing one never changes a document that is there. {{ many(5, 'template') }} are for designs, one of which is picked as a design is made. Reading this page records no run.</p>
  </section>
</template>
