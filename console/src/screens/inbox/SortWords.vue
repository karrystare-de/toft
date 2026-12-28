<script setup lang="ts">
// The title, the day and the tags that the one that is sorted gets as it is filed, filled in with what it
// says itself (`saying.ts`). A task and a file keep their title: their own pages change it.
import { ref } from 'vue'
import { tagsIn } from '../artifacts/tagged'
import TagField from '../artifacts/TagField.vue'
import DayPick from '../tasks/DayPick.vue'
import type { Pick } from './sorting'

const props = defineProps<{ level: string; isDocument: boolean; isTask: boolean; title: string; due: string; readDay: string | undefined; tags: string[]; fixed: string | null }>()
const pick = defineModel<Pick>({ required: true })
const say = (words: Partial<Pick>) => { pick.value = { ...pick.value, ...words } }
const tagText = ref(pick.value.tags && props.tags.join(', ')) // as it is typed: `dwh,` is no tag less
function tag(text: string): void {
  tagText.value = text
  say({ tags: tagsIn(text) })
}
const typedIn = (event: Event) => (event.target as HTMLInputElement).value
</script>

<template>
  <label v-if="isDocument" class="stack part">
    <span class="choices-name bare">Title</span>
    <input :value="title" type="text" class="line" maxlength="200" autocomplete="one-time-code" form="nowhere" :readonly="!!fixed" @input="say({ title: typedIn($event) })">
  </label>
  <div v-if="isTask" class="stack part">
    <span class="choices-name bare">Due</span>
    <DayPick :key="readDay" label="Due" none :picked="due" :unavailable="fixed" @pick="say({ due: $event })" @type="say({ due: $event || 'none' })" />
  </div>
  <label class="stack part">
    <span class="choices-name bare">Tags</span>
    <TagField :model-value="tagText ?? tags.join(', ')" several :level="level" label="Tags" :maxlength="500" placeholder="oracle, dwh" :readonly="!!fixed" @update:model-value="tag" />
  </label>
</template>
