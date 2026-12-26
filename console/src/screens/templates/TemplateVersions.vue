<script setup lang="ts">
// Each version that the level had of its own, also while it uses the built-in one: any of them goes
// into the text, where Save makes it the one that is used.
import { computed, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { attempt } from '../../notices'
import { usePoll } from '../../poll'
import { ago, wholeMoment } from '../../time'
import type { Template, Version } from './shapes'
import { ownOf, type Working } from './working'

const props = defineProps<{ working: Working }>()
const versions = shallowRef<Version[]>([])
const latest = computed(() => props.working.page?.latest ?? 0)
usePoll<{ versions: Version[] }>({
  ask: (signal) => (latest.value ? get(inLevel(props.working.level, 'templates', props.working.name, 'versions'), {}, signal) : Promise.resolve({ versions: [] })),
  got: (answer) => { versions.value = answer.versions },
  every: () => null,
  key: () => `${latest.value} ${props.working.version}`,
})
const FIRST = 8 // that show at first
const all = shallowRef(false)
const rows = computed(() => (all.value ? versions.value : versions.value.slice(0, FIRST)))
async function putIn(which: { from_version: number } | { builtin: true }): Promise<void> {
  const { working } = props
  const said = 'builtin' in which ? 'the built-in one' : `version ${which.from_version}`
  await attempt(async () => {
    const { text, fields } = await get<Template>(inLevel(working.level, 'templates', working.name), which)
    working.replace({ text, own: ownOf(fields) }, `The text and the fields are those of ${said} now. Save to use it.`)
  })
}
</script>

<template>
  <section v-if="versions.length" class="card" aria-label="Earlier versions">
    <h2>Its versions</h2>
    <ul class="template-versions">
      <li v-for="one in rows" :key="one.version">
        <span class="grow"><b>Version {{ one.version }}</b><span v-if="one.in_use" class="pill template-own">used now</span><span class="muted small" :title="wholeMoment(one.saved_at)">saved {{ ago(one.saved_at) }}</span></span>
        <KeyButton v-if="!working.isTheirs" alike small :unavailable="working.fixed ?? (one.in_use && !working.isTyped ? 'It is the one that shows' : null)" @press="putIn({ from_version: one.version })">Put it in<span class="hidden">: version {{ one.version }}</span></KeyButton>
      </li>
      <li>
        <span class="grow"><b>The built-in one</b><span v-if="!working.version" class="pill is-quiet">used now</span></span>
        <KeyButton v-if="!working.isTheirs" alike small :unavailable="working.fixed ?? (!working.version && !working.isTyped ? 'It is the one that shows' : null)" @press="putIn({ builtin: true })">Put it in<span class="hidden">: the built-in one</span></KeyButton>
      </li>
    </ul>
    <KeyButton v-if="versions.length > FIRST" alike small @press="all = !all">{{ all ? 'Fewer of them' : `All ${versions.length} of them` }}</KeyButton>
    <p v-if="!working.isTheirs" class="muted small">Put one in to use it again: it goes into the text, and Save makes it the next version.</p>
  </section>
</template>
