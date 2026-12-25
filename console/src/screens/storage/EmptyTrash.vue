<script setup lang="ts">
// The question before the trash is emptied: how much of it, and what that is, by name. Nothing takes
// it back, so its yes has a key of its own.
import { computed, ref } from 'vue'
import ChoiceRow from '../../components/ChoiceRow.vue'
import ConfirmBox from '../../components/ConfirmBox.vue'
import { start } from '../../levels'
import { humanSize } from '../../size'
import { visible } from '../../text'
import CommandLine from './CommandLine.vue'
import type { Emptying } from './shapes'
import { counted, days, sizeOf } from './trash'

const props = defineProps<{ level: string; of: Emptying }>()
const emit = defineEmits<{ keep: []; empty: [which: 'past' | 'all'] }>()

const which = ref<string>(props.of.past.ids.length ? 'past' : 'all')
const going = computed(() => props.of[which.value === 'past' ? 'past' : 'all'])
const kept = computed(() => days(props.of.trash_days))
const choices = computed(() => [
  { value: 'past', label: `Past ${kept.value}`, count: props.of.past.ids.length }, { value: 'all', label: 'Everything', count: props.of.all.ids.length },
])
const more = computed(() => going.value.ids.length - going.value.first.length)
const command = computed(() => `${start.value?.toft ?? 'toft'} --tenant ${props.level} storage gc${which.value === 'all' ? ' --older-than 0s' : ''}`)
const nothing = computed(() => (going.value.ids.length ? null : `Nothing is past its ${kept.value}, so nothing would go`))
</script>

<template>
  <ConfirmBox
    over danger :title="`Delete ${counted(going.ids.length)} for good?`" keep="Keep them" does="Delete them for good" by="yes" :cannot="nothing"
    @keep="emit('keep')" @act="emit('empty', which === 'past' ? 'past' : 'all')"
  >
    <span>{{ humanSize(going.bytes) }} becomes free. This can’t be undone.</span>
    <ChoiceRow v-model="which" name="How much of it" act="when" :choices="choices" chips />
    <p v-if="nothing" class="trash-going muted">{{ nothing }}.</p>
    <ul v-else class="trash-going" aria-label="What goes">
      <li v-for="entry in going.first" :key="entry.name"><span class="mono">{{ visible(entry.name) }}</span><span class="muted">{{ sizeOf(entry) }}</span></li>
      <li v-if="more" class="muted">and {{ more.toLocaleString('en-US') }} more</li>
    </ul>
    <CommandLine :command="command" />
  </ConfirmBox>
</template>
