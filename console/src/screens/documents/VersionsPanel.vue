<script setup lang="ts">
// A document's versions, the newest first: two of them can be compared, and an older one brought
// back.
import { computed, ref, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import CompareBox from './CompareBox.vue'
import type { Version, Versions } from './shapes'

const PAGE = 30
const props = defineProps<{ level: string; id: string; latest: number; fixed: string | null; bringBack: (version: number) => Promise<boolean> }>()
const versions = shallowRef<Version[]>([])
const more = ref(false)
const limit = ref(PAGE)
usePoll<Versions>({
  ask: (signal) => get(inLevel(props.level, 'documents', props.id, 'versions'), { limit: limit.value }, signal),
  got: (answer) => { versions.value = answer.versions; more.value = answer.more },
  every: () => 30_000,
  key: () => `${props.latest} ${limit.value}`,
})
const picked = ref<number[]>([])
function toggle(version: number): void {
  picked.value = picked.value.includes(version)
    ? picked.value.filter((one) => one !== version)
    : [...picked.value.slice(-1), version] // the third takes the place of the first
}
const pair = computed(() => [...picked.value].sort((a, b) => a - b))
const comparing = ref(false)
async function restore(): Promise<void> {
  const [older] = pair.value
  if (older === undefined || !await props.bringBack(older)) return
  comparing.value = false
  picked.value = []
}
</script>

<template>
  <div class="row">
    <span class="muted small grow">Tick two versions to compare them.</span>
    <KeyButton keys="Alt+P" small :unavailable="pair.length === 2 ? null : 'Tick two versions first'" @press="comparing = true">Compare{{ pair.length === 2 ? ` ${pair.join(' and ')}` : '' }}</KeyButton>
  </div>
  <label v-for="one in versions" :key="one.version" class="version" :class="{ on: picked.includes(one.version) }">
    <input type="checkbox" :checked="picked.includes(one.version)" :aria-label="`Version ${one.version}`" @change="toggle(one.version)">
    <span>
      <b>v{{ one.version }}</b>{{ ' ' }}<span v-if="one.name">{{ visible(one.name) }}</span>{{ ' ' }}
      <span class="muted small" :title="wholeMoment(one.saved_at)">{{ ago(one.saved_at) }} · {{ one.version === 1 ? 'the first' : `+${one.added} −${one.removed}` }}</span>
    </span>
  </label>
  <KeyButton v-if="more" keys="Alt+U" small @press="limit += PAGE">Older versions</KeyButton>
  <CompareBox
    v-if="comparing && pair.length === 2" :id="id" :level="level" :a="pair[0]!" :b="pair[1]!" restores :fixed="fixed"
    :title="`Version ${pair[0]} → version ${pair[1]}`" @close="comparing = false" @restore="restore"
  />
</template>
