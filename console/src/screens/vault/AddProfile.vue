<script setup lang="ts">
// The form of a new profile over a page that is not the vault's.
import ProfileForm from './ProfileForm.vue'
import { useActs, useForms } from './vault'

const props = defineProps<{ level: string }>()
const emit = defineEmits<{ cancel: []; kept: [] }>()
const { forms } = useForms(() => props.level)
const { keep } = useActs(() => props.level, () => Promise.resolve())
</script>

<template>
  <ProfileForm v-if="forms" :level="level" :forms="forms" :keep="keep" @cancel="emit('cancel')" @kept="emit('kept')" />
</template>
