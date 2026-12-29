<script setup lang="ts">
// The form of a new profile over a page that is not the vault's.
import ProfileForm from './ProfileForm.vue'
import { useActs, useForms } from './vault'

const props = defineProps<{ level: string; kept: () => unknown }>()
const emit = defineEmits<{ cancel: [] }>()
const { forms } = useForms(() => props.level)
const { keep } = useActs(() => props.level, () => Promise.resolve())
</script>

<template>
  <ProfileForm v-if="forms" :level="level" :forms="forms" :keep="keep" :kept="kept" @cancel="emit('cancel')" />
</template>
