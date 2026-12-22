<script setup lang="ts">
import { computed, ref } from 'vue'
import type { TooltipInstance } from 'element-plus'
import { ChatRound, Close, CopyDocument, Folder, Monitor, MoreFilled } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import { phone } from '@/layouts/phone'
import { copyText } from '@/utils/clipboard'
import type { RemoteProject } from './handoff'

defineProps<{ project: RemoteProject; device?: string; count?: number; partial?: boolean }>()
const touch = computed(() => phone.value || window.matchMedia?.('(hover: none)').matches)
const card = ref<TooltipInstance>()
const shown = ref(false)
function dismiss(event: KeyboardEvent) {
  if (!shown.value) return
  event.stopPropagation()
  event.preventDefault()
  card.value?.hide()
}
</script>

<template>
  <div class="project-info" @keydown.esc="dismiss">
    <slot v-if="touch" />
    <el-tooltip ref="card" :trigger="touch ? 'click' : 'hover'" :trigger-keys="[]" :show-arrow="false" effect="light"
      :show-after="touch ? 0 : 320" :hide-after="140" :persistent="false" :placement="touch ? 'bottom-end' : 'right-start'"
      @show="shown = true" @hide="shown = false"
      :popper-style="{ borderRadius: '14px', padding: '12px 14px', boxShadow: 'var(--lab-composer-shadow)' }">
      <el-button v-if="touch" :aria-label="'查看「' + project.name + '」项目信息'" class="icon-only" text circle :icon="MoreFilled" />
      <!-- The popper manages aria-expanded on its anchor. The folder button owns its own expanded state. -->
      <div v-else class="anchor" @focusin="card?.onOpen($event)" @focusout="card?.onClose($event)">
        <slot /><span v-if="$slots.action" class="action"><slot name="action" /></span>
      </div>
      <template #content>
        <div class="project-card" @keydown.esc="dismiss">
          <strong>
            <el-icon><Folder /></el-icon><span>{{ project.name }}</span>
            <template v-if="touch">
              <slot name="action" />
              <IconButton label="关闭项目信息" :icon="Close" @click="card?.hide()" />
            </template>
          </strong>
          <div v-if="count != null"><el-icon><ChatRound /></el-icon>{{ partial ? '已加载 ' : '' }}{{ count }} 次聊天</div>
          <div v-if="device"><el-icon><Monitor /></el-icon>{{ device }}</div>
          <div v-if="project.path != null || project.hint" class="location">
            <el-icon><Folder /></el-icon><span>{{ project.path || project.hint || '未关联文件夹' }}</span>
            <IconButton v-if="project.path" label="复制项目路径" :icon="CopyDocument" @click="copyText(project.path)" />
          </div>
        </div>
      </template>
    </el-tooltip>
  </div>
</template>

<style scoped>
.project-info, .anchor { display: flex; align-items: center; flex: 1; min-width: 0; }
.action { display: flex; }
.anchor:not(:hover, :focus-within) .action { opacity: 0; }
.project-card { display: grid; gap: 8px; width: min(300px, 100vw - 60px); font-size: var(--el-font-size-base);
  color: var(--lab-text-2); overflow-wrap: anywhere; }
.project-card > * { display: flex; align-items: center; gap: 8px; }
.project-card strong { color: var(--lab-text); }
.el-icon { flex: none; }
.location { padding-top: 8px; border-top: 1px solid var(--lab-border); }
.project-card strong span, .location span { flex: 1; min-width: 0; user-select: text; }
.location span { overflow: auto; max-height: 40dvh; }
</style>
