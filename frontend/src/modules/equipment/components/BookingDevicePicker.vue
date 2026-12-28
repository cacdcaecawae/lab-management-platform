<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { ArrowDown, Search } from '@element-plus/icons-vue'
import type { Equipment } from '@/api/types'
import { STATUS } from '@/utils/format'

const props = defineProps<{ equipment: Equipment[]; colorOf: (id: number) => string }>()
const shown = defineModel<number[]>({ required: true })
const mine = defineModel<1 | ''>('mine', { required: true })
const open = ref(false)
const panel = useId()
const search = ref('')
const term = computed(() => search.value.trim().toLowerCase())
const matches = computed(() => term.value
  ? props.equipment.filter((e) => `${e.code} ${e.name}`.toLowerCase().includes(term.value))
  : props.equipment)
const all = computed(() => {
  const selected = new Set(shown.value)
  return props.equipment.length > 0 && props.equipment.every((e) => selected.has(e.id))
})
const single = computed(() => shown.value.length === 1 ? props.equipment.find((e) => e.id === shown.value[0]) : undefined)
const summary = computed(() => single.value?.code || `设备 ${shown.value.length} / ${props.equipment.length}`)

function showMatches() {
  shown.value = matches.value.map((e) => e.id)
  search.value = ''
  open.value = false
}
</script>

<template>
  <div class="device-head">
    <span class="desktop">{{ summary }}</span>
    <button
      type="button" class="toggle" :aria-label="`筛选设备，${summary}`"
      :aria-controls="panel" :aria-expanded="open" @click="open = !open"
    >
      <span>{{ summary }}</span>
      <el-icon><ArrowDown /></el-icon>
    </button>
    <el-checkbox v-model="mine" :true-value="1" false-value="">只看我的</el-checkbox>
  </div>
  <div :id="panel" class="options" :class="{ open }">
    <el-input
      v-if="equipment.length > 6" v-model="search" clearable :prefix-icon="Search"
      placeholder="搜索编号、名称" aria-label="搜索设备编号、名称"
    />
    <div v-if="equipment.length" class="controls">
      <el-checkbox
        :model-value="all" :indeterminate="shown.length > 0 && !all"
        @change="(on) => (shown = on ? equipment.map((e) => e.id) : [])"
      >全部设备</el-checkbox>
      <el-button v-if="term" link type="primary" :disabled="!matches.length" @click="showMatches">
        只看匹配（{{ matches.length }}）
      </el-button>
    </div>
    <el-checkbox-group v-if="matches.length" v-model="shown" class="devices" aria-label="显示哪些设备">
      <el-checkbox v-for="e in matches" :key="e.id" :value="e.id">
        <span class="swatch" :style="{ background: colorOf(e.id) }" />
        <span class="code">{{ e.code }}</span> {{ e.name }}
        <span v-if="e.status !== 'available'" class="muted">· {{ STATUS[e.status].label }}</span>
      </el-checkbox>
    </el-checkbox-group>
    <p v-else class="muted">{{ equipment.length ? '没有匹配的设备' : '暂无设备' }}</p>
  </div>
</template>

<style scoped>
.device-head,
.controls {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0 8px;
}
.device-head {
  padding-top: 8px;
  border-top: 1px solid var(--lab-border);
  font-weight: 600;
}
.toggle {
  display: none;
}
.devices {
  display: flex;
  flex-direction: column;
  max-height: clamp(150px, 100dvh - 560px, 400px);
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 0 3px;
}
.devices .el-checkbox {
  height: auto;
  min-height: 32px;
  margin-right: 0;
  white-space: normal;
  overflow-wrap: anywhere;
  border-radius: var(--lab-radius-sm);
}
.devices .el-checkbox:hover { background: var(--lab-bg-subtle); }
.devices :deep(.el-checkbox__label) { font-weight: 400; }
.devices .code { font-weight: 500; }
:deep(.el-checkbox__input.is-checked + .el-checkbox__label) {
  color: var(--lab-text);
}
.swatch {
  display: inline-block;
  width: 10px;
  height: 10px;
  margin-right: 6px;
  border-radius: 3px;
  vertical-align: -1px;
}
@media (max-width: 1100px) {
  .device-head {
    padding-top: 0;
    border-top: 0;
  }
  .desktop,
  .options:not(.open) {
    display: none;
  }
  .toggle {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 0;
    min-height: 36px;
    color: var(--lab-text);
    font: inherit;
    border: 0;
    background: none;
    cursor: pointer;
    overflow-wrap: anywhere;
  }
  .toggle[aria-expanded='true'] .el-icon {
    transform: rotate(180deg);
  }
  .devices {
    max-height: min(36dvh, 280px);
  }
  .devices .el-checkbox {
    min-height: 40px;
  }
}
</style>
