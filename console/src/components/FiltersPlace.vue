<script setup lang="ts">
// Where the button for a page's filters stands while they have no column of their own: beside the field that
// filters by words (`PageFilters.vue`).
import { onBeforeUnmount, onMounted, useTemplateRef } from 'vue'
import { usePageRoom } from '../pageroom'

const { place } = usePageRoom()
const box = useTemplateRef('box')
onMounted(() => { place.value = box.value })
onBeforeUnmount(() => { if (place.value === box.value) place.value = null })
</script>

<template><span ref="box" class="filters-place" /></template>
