<script setup lang="ts">
// A document's versions, the newest first: two of them can be compared, and an older one brought
// back. One of a design's is its baseline.
import { computed, ref, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import type { DesignActs } from '../designs/design'
import CompareBox from './CompareBox.vue'
import type { Version, Versions } from './shapes'

const PAGE = 30
const props = defineProps<{ level: string; id: string; latest: number; fixed: string | null; bringBack: (version: number) => Promise<boolean>; baseline?: DesignActs
  /** Something else on the page compares now, and has the key. */
  keyless?: boolean }>()
const versions = shallowRef<Version[]>([])
const more = ref(false)
const limit = ref(PAGE)
usePoll<Versions>({
  ask: (signal) => get(inLevel(props.level, 'documents', props.id, 'versions'), { limit: limit.value }, signal),
  got: (answer) => { versions.value = answer.versions; more.value = answer.more },
  every: () => 30_000,
  key: () => `${props.latest} ${limit.value}`,
})
const marked = computed(() => props.baseline?.design.value?.baseline ?? null)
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
    <KeyButton v-bind="keyless ? { alike: true as const } : { act: 'compare' as const }" small :unavailable="pair.length === 2 ? null : 'Tick two versions first'" @press="comparing = true">Compare{{ pair.length === 2 ? ` ${pair.join(' and ')}` : '' }}</KeyButton>
  </div>
  <div v-for="one in versions" :key="one.version" class="version" :class="{ on: picked.includes(one.version) }">
    <label>
      <input type="checkbox" :checked="picked.includes(one.version)" :aria-label="`Version ${one.version}`" @change="toggle(one.version)">
      <span>
        <b>v{{ one.version }}</b>{{ ' ' }}<span v-if="one.name">{{ visible(one.name) }}</span>{{ ' ' }}
        <span class="muted small" :title="wholeMoment(one.saved_at)">{{ ago(one.saved_at) }} · {{ one.version === 1 ? 'the first' : `+${one.added} −${one.removed}` }}</span>
      </span>
    </label>
    <div v-if="props.baseline?.design.value && (!fixed || one.version === marked)" class="row version-mark">
      <span v-if="one.version === marked" class="pill stage-designed">baseline</span>
      <KeyButton v-if="!fixed" alike small look="bare" :unavailable="props.baseline.making.value" @press="one.version === marked ? props.baseline.unmark() : props.baseline.mark(one.version)">
        {{ one.version === marked ? 'Take it off' : 'Mark as baseline' }}<span class="hidden">: version {{ one.version }}</span>
      </KeyButton>
    </div>
  </div>
  <KeyButton v-if="more" act="showMore" small @press="limit += PAGE">Older versions</KeyButton>
  <CompareBox
    v-if="comparing && pair.length === 2" :id="id" :level="level" :a="pair[0]!" :b="pair[1]!" restores :fixed="fixed"
    :title="`Version ${pair[0]} → version ${pair[1]}`" @close="comparing = false" @restore="restore"
  />
</template>
