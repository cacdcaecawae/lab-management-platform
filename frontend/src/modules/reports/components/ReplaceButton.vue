<script setup lang="ts">
import type { UploadFile } from 'element-plus'
import type { WeeklyReport } from '@/api/types'
import { ACCEPT, packageOf, useHandIn } from '../handIn'

// Pick another package for the same week, right here.
const props = defineProps<{ week: string }>()
const emit = defineEmits<{ saved: [report: WeeklyReport] }>()
const { percent, handIn, cancel } = useHandIn((r) => emit('saved', r))
function choose(picked: UploadFile) {
  const file = packageOf(picked)
  if (file) void handIn(props.week, file)
}
</script>

<template>
  <el-button v-if="percent !== null" :loading="percent === 100" @click="cancel">{{ percent < 100 ? `${percent}% · 取消` : '替换' }}</el-button>
  <el-upload v-else :accept="ACCEPT" :auto-upload="false" :show-file-list="false" :on-change="choose"><el-button>替换</el-button></el-upload>
</template>
