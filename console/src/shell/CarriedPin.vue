<script setup lang="ts">
// There while a pin is carried with the mouse: Esc puts it back, before whatever Esc does on the page beside it.
import { useKey, useOwnKeys } from '../keys'

const emit = defineEmits<{ back: [] }>()
useOwnKeys()
useKey(() => 'cancel', () => emit('back'), { does: () => 'Put the pin back' })
</script>

<template><slot /></template>
