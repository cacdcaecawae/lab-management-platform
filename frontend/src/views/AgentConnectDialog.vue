<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { CopyDocument } from '@element-plus/icons-vue'
import { agentApi, type AgentConnection } from '@/api/agent'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import { copyText } from '@/utils/clipboard'

const props = defineProps<{ connected: AgentConnection[] }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const ADDRESS = `${location.origin}/api/mcp`
// What to do, what to copy. One command at a time: the Windows command prompt drops the lines pasted behind the first.
const TOOLS = {
  codex: { name: 'Codex', steps: [['在终端运行，浏览器打开后点「授权」', `codex mcp add phase --url ${ADDRESS}`]] },
  claude: { name: 'Claude Code', steps: [
    ['在终端运行', `claude mcp add --scope user --transport http phase ${ADDRESS}`],
    ['再运行这条，浏览器打开后点「授权」', 'claude mcp login phase'],
    ['提示 phase 已存在时，先运行这条，再从头来', 'claude mcp remove --scope user phase'],
  ] },
  desktop: { name: 'ChatGPT 桌面端', steps: [['', ADDRESS]] },
} as const
const picked = ref<keyof typeof TOOLS>('codex')
const tool = computed(() => TOOLS[picked.value])

// The member agrees in another tab or window and comes back here.
let asking = false
async function look() {
  if (asking || document.hidden) return
  asking = true
  const rows = await agentApi.connections().catch(() => [])
  asking = false
  const row = rows.find(r => !props.connected.some(c => c.id === r.id))
  if (!row) return
  ElMessage.success(`${row.client} 已接入`)
  emit('close')
  emit('saved')
}
onMounted(() => {
  window.addEventListener('focus', look)
  document.addEventListener('visibilitychange', look)
})
onBeforeUnmount(() => {
  asking = true // an answer still on its way closes nothing
  window.removeEventListener('focus', look)
  document.removeEventListener('visibilitychange', look)
})
</script>

<template>
  <FormDialog :model-value="true" title="接入 MCP 服务" readonly @update:model-value="emit('close')">
    <template #before>
      <el-radio-group v-model="picked" aria-label="哪个工具">
        <el-radio-button v-for="(t, key) in TOOLS" :key="key" :value="key">{{ t.name }}</el-radio-button>
      </el-radio-group>
      <ol v-if="picked === 'desktop'">
        <li>设置 → MCP 服务器 → 添加服务器</li>
        <li>名称填 phase，选「流式 HTTP」，URL 填下面的地址</li>
        <li>保存并重启，点「进行身份验证」，再在浏览器点「授权」</li>
      </ol>
      <template v-for="[text, copy] in tool.steps" :key="copy">
        <p v-if="text">{{ text }}</p>
        <div class="command">
          <pre tabindex="0" :aria-label="picked === 'desktop' ? '地址' : '命令'">{{ copy }}</pre>
          <IconButton :icon="CopyDocument" label="复制" @click="copyText(copy)" />
        </div>
      </template>
    </template>
  </FormDialog>
</template>

<style scoped>
p, ol { margin: 20px 0 12px; }
ol { padding-left: 20px; line-height: 1.9; }
.command { display: flex; align-items: flex-start; gap: 8px; padding: 12px 8px 12px 16px; background: var(--lab-bg-subtle); border-radius: var(--lab-radius); }
pre { flex: 1; min-width: 0; margin: 4px 0; font-family: var(--lab-mono); font-size: var(--lab-caption); line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
