<script setup lang="ts">
// A part of a page that opens over it, such as a menu: its keys come before the page's until it goes.
import { useOwnKeys } from '../keys'

useOwnKeys()
</script>

<template><slot /></template>
