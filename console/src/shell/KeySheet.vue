<script setup lang="ts">
// The keys that worked as it opened, in groups: each is what registered it, so none is written here.
// The focus goes back to where it was.
import { onBeforeUnmount, onMounted, useTemplateRef } from 'vue'
import KeyButton from '../components/KeyButton.vue'
import KeyHint from '../components/KeyHint.vue'
import { giveBack } from '../focus'
import { focusedNow, type KeyGroup, useOwnKeys } from '../keys'
import { closeBox, openOver } from '../modal'
import GoList from './GoList.vue'

/** `letters`: when G does something, `''` for now; null under a box, where it does nothing. */
defineProps<{ of: string; groups: KeyGroup[]; letters: string | null; level: string | null }>()
const emit = defineEmits<{ close: [] }>()
useOwnKeys(true)
const box = useTemplateRef('box')
const before = focusedNow()
onMounted(() => {
  openOver(box.value)
  box.value?.focus() // the arrows scroll it
})
onBeforeUnmount(() => {
  closeBox(box.value)
  giveBack(before)
})
</script>

<template>
  <dialog ref="box" class="key-sheet" aria-label="Keys of this page" tabindex="-1" @cancel.self.prevent="emit('close')" @click.self="emit('close')">
    <div class="key-all">
      <div class="row top">
        <div class="grow">
          <h2>Keys of this page</h2>
          <div class="muted">{{ of }}. What stands here works now.</div>
        </div>
        <KeyButton act="cancel" @press="emit('close')">Close</KeyButton>
      </div>
      <div class="key-cols">
        <section v-for="group in groups" :key="group.name" class="key-group" :aria-label="group.name">
          <h3>{{ group.name }}</h3>
          <ul v-if="group.lines.length">
            <li v-for="line in group.lines" :key="`${line.keys} ${line.does}`" class="key-line">
              <span>{{ line.does }}</span>
              <span class="combos">
                <template v-for="(keys, at) in line.keys.split(' | ')" :key="keys">
                  <span v-if="at">{{ line.joined ?? 'or' }}</span><KeyHint :keys="keys" said />
                </template>
              </span>
            </li>
          </ul>
          <p v-if="group.later" class="muted small">{{ group.later }}</p>
        </section>
      </div>
      <section v-if="letters !== null" aria-label="Go to a screen">
        <h3>{{ level === null ? 'Go to a screen: G, then the letter' : 'Go to a screen or a pin: G, then the letter or the number' }}{{ letters }}</h3>
        <GoList :level="level" @go="emit('close')" />
      </section>
    </div>
  </dialog>
</template>
