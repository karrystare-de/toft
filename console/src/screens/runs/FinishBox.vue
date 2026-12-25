<script setup lang="ts">
// The question before an open session is finished: here, and beside a notebook.
import ConfirmBox from '../../components/ConfirmBox.vue'

defineProps<{ of: string; jobs: number }>()
const emit = defineEmits<{ keep: []; act: [] }>()
</script>

<template>
  <ConfirmBox over :title="`Finish the session of ${of}?`" keep="Keep it open" does="Finish now" @keep="emit('keep')" @act="emit('act')">
    <ul>
      <li>Only a session whose process is gone is finished. One that still runs is left as it is: close it there.</li>
      <li>{{ jobs ? 'Its running jobs go on, and this console holds them.' : 'It has no running job.' }}</li>
      <li>Its temp scopes are cleared, and the runs it left end as interrupted.</li>
      <li>It can't be resumed afterwards: the next <code>toft.init()</code> there opens a new one.</li>
    </ul>
  </ConfirmBox>
</template>
