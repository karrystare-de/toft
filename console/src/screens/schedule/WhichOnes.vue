<script setup lang="ts">
// One day of a series, or every one: asked before either is moved or removed. Enter is the one day, which
// is the smaller of the two; every one has a key of its own.
import ConfirmBox from '../../components/ConfirmBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import type { Scope } from './changes'

defineProps<{ title: string; only: string; keep: string; over?: boolean; danger?: boolean }>()
const emit = defineEmits<{ pick: [which: Scope]; keep: [] }>()
</script>

<template>
  <ConfirmBox :title="title" :keep="keep" :does="only" :over="over" :danger="danger" @keep="emit('keep')" @act="emit('pick', 'one')">
    <span><slot /></span>
    <div class="row"><KeyButton act="yes" @press="emit('pick', 'every')">Every one</KeyButton></div>
  </ConfirmBox>
</template>
