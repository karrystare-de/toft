<script setup lang="ts">
// In place of a page whose own part of the console did not come.
import ErrorBox from '../../components/ErrorBox.vue'

const ISSUE = {
  code: 'PAGE_NOT_LOADED',
  message: 'the library’s page could not be loaded',
  hint: 'Reload the page. If the console was stopped, start it again with toft console.',
}
</script>

<template>
  <section class="page"><ErrorBox :issue="ISSUE" /></section>
</template>
