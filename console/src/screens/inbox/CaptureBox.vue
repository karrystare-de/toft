<script setup lang="ts">
// Quick capture (screen 3), over whatever shows, a form and a question too. It says which level it
// goes to: the one it was opened in, also when the page behind it goes on to another.
import { computed, onMounted, ref, useTemplateRef } from 'vue'
import FormBox from '../../components/FormBox.vue'
import { labelOf, levelNamed } from '../../levels'
import { useSecond } from '../../moment'
import { visible } from '../../text'
import { toneOf } from '../../tones'
import CaptureForm from './CaptureForm.vue'
import { capturing, type Capturing } from './capturing'

const props = defineProps<{ to: Capturing }>()
useSecond({ isInto: props.to.text !== undefined }) // as Ctrl+K gives it
const label = computed(() => visible(labelOf(props.to.level)))
const isLog = ref(false)
const form = useTemplateRef('form')
onMounted(() => form.value?.begin()) // after the dialog itself opened, which gives nothing the focus before
const close = () => { capturing.value = null }
</script>

<template>
  <FormBox class="capture-box" :title="isLog ? `Quick capture to today’s log of ${label}` : `Quick capture to ${label}’s Inbox`" @cancel="close">
    <template #title>
      Quick capture <span class="capture-to" :class="toneOf(levelNamed(to.level))">{{ isLog ? 'to today’s log of ' : 'to ' }}<b>{{ label }}</b>{{ isLog ? '' : '’s Inbox' }}</span>
    </template>
    <p v-if="to.fromGlobal" class="muted small">Global holds nothing of its own, so this goes to Personal.</p>
    <CaptureForm ref="form" :to="to" @log="isLog = $event" @close="close" />
  </FormBox>
</template>
