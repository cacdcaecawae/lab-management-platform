<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowLeft, ArrowRight, Close, Download, ZoomIn, ZoomOut } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import { showError } from '@/utils/errors'
import { assistant, fileUrl, isImage, previewUrl, type Attachment } from './api'

const props = defineProps<{ file: Attachment; overlay: boolean }>()
const emit = defineEmits<{ close: [] }>()
const page = ref(1)
const zoom = ref(100)
const text = ref('')
const failed = ref(false)
const retry = ref(0)
const picture = computed(() => !!props.file.pages || isImage(props.file))
const sheet = ref<HTMLElement>()
watch([() => props.file.id, retry], async ([id], _, cleanup) => {
  let ignore = false
  cleanup(() => { ignore = true })
  page.value = 1
  text.value = ''
  zoom.value = 100
  failed.value = false
  if (!picture.value) {
    try {
      const result = await assistant.text(id)
      if (!ignore) text.value = result.text
    } catch (err) {
      if (!ignore) {
        failed.value = true
        showError(err)
      }
    }
  }
}, { immediate: true })

watch(page, () => {
  failed.value = false
  sheet.value?.scrollTo(0, 0)
})
function key(event: KeyboardEvent) {
  if (event.key === 'Escape' && !props.overlay) emit('close')
  if (!(event.target instanceof Element) || !event.target.closest('.doc-view')) return
  if (event.key === 'ArrowLeft' && page.value > 1) page.value--
  if (event.key === 'ArrowRight' && page.value < props.file.pages) page.value++
}
onMounted(() => window.addEventListener('keydown', key))
onBeforeUnmount(() => window.removeEventListener('keydown', key))
</script>

<template>
  <section class="doc-view" aria-label="文档预览">
    <div class="controls">
      <strong :title="file.name">{{ file.name }}</strong>
      <IconButton :icon="Download" tag="a" :href="fileUrl(file.id)" :download="file.name" label="下载原件" />
      <IconButton :icon="Close" label="关闭预览" @click="emit('close')" />
    </div>
    <div ref="sheet" class="sheet" tabindex="0">
      <el-result v-if="failed" icon="warning" title="预览加载失败">
        <template #extra><el-button @click="picture ? failed = false : retry++">重试</el-button></template>
      </el-result>
      <img v-else-if="picture" :key="file.id + '-' + page" :src="previewUrl(file, page)" :style="{ width: zoom + '%' }"
           :alt="file.name + ' 第 ' + page + ' 页'" @error="failed = true" />
      <pre v-else>{{ text }}</pre>
    </div>
    <div v-if="picture" class="controls paging">
      <template v-if="file.pages">
        <IconButton :icon="ArrowLeft" label="上一页" :disabled="page === 1" @click="page--" />
        <span aria-live="polite">{{ page }} / {{ file.pages }}{{ file.pages === 12 ? '（预览）' : '' }}</span>
        <IconButton :icon="ArrowRight" label="下一页" :disabled="page === file.pages" @click="page++" />
      </template>
      <IconButton :icon="ZoomOut" label="缩小" :disabled="zoom <= 75" @click="zoom -= 25" />
      <span>{{ zoom }}%</span>
      <IconButton :icon="ZoomIn" label="放大" :disabled="zoom >= 250" @click="zoom += 25" />
    </div>
  </section>
</template>

<style scoped>
.doc-view {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-width: 0;
  background: var(--lab-bg-card);
}
.controls { display: flex; align-items: center; gap: 4px; padding: 12px; }
.controls strong { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sheet { flex: 1; overflow: auto; padding: 12px; background: var(--lab-bg); }
img, pre { display: block; margin: auto; box-shadow: var(--lab-shadow-card); }
pre { white-space: pre-wrap; overflow-wrap: anywhere; background: var(--lab-bg-card); padding: 16px; }
.paging { justify-content: center; font-size: var(--lab-caption); color: var(--lab-text-2); }
</style>
