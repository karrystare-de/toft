<script setup lang="ts">
const SHAPES = {
  back: 'M15 6l-6 6 6 6',
  forward: 'M9 6l6 6-6 6',
  menu: 'M4 6h16M4 12h16M4 18h16',
  filters: 'M4 6h16M7 12h10M10 18h4',
  search: 'M4 11a7 7 0 1 0 14 0a7 7 0 1 0 -14 0M20 20l-3.5-3.5',
  plus: 'M12 5v14M5 12h14',
  tab: 'M4 19V6h6l2 3h8v10zM12 11.5v5M9.5 14h5',
  beside: 'M4 5h16v14H4zM12 5v14',
  lock: 'M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3',
  close: 'M7 7l10 10M17 7L7 17',
  folder: 'M4 19V6h6l2 3h8v10z',
  file: 'M6 3h8l4 4v14H6zM14 3v4h4',
  putBack: 'M9 5L4 10l5 5M4 10h10.5a5 5 0 0 1 0 10H9',
  link: 'M9 15l6-6M10 6h8v8M6 10v8h8',
  tick: 'M5 13l4.5 4.5L19 7',
  focus: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5',
  pen: 'M4 20l1-4.5L16.5 4l3.5 3.5L8.5 19z',
  warning: 'M12 4l9 16H3zM12 10.5v4M12 17v.2',
}
defineProps<{ shape: keyof typeof SHAPES }>()
</script>

<template>
  <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path :d="SHAPES[shape]" /></svg>
</template>
