<script setup lang="ts">
import type { EvidenceFact } from '~/types/workbench'

defineProps<{ items: EvidenceFact[] }>()
</script>

<template>
  <ul v-if="items.length" class="evidence-list">
    <li v-for="(item, index) in items" :key="`${item.kind}-${index}`" class="evidence-item">
      <div class="evidence-fact">{{ item.fact }}</div>
      <div class="evidence-meta">
        <span class="evidence-tag kind">{{ item.kind }}</span>
        <span class="evidence-tag">Confidence: {{ item.confidence || 'unknown' }}</span>
        <span v-if="item.source" class="evidence-tag">Source: {{ item.source }}</span>
      </div>
    </li>
  </ul>
  <p v-else class="empty-list">No items returned.</p>
</template>
