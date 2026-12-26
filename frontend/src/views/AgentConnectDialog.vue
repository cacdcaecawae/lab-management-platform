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
// For any client, so that nobody has to know where its settings are. Holds no secret.
const PROMPT = `请把 Phase（课题组科研平台）接入你自己。它是一个远程 MCP 服务器：
- 名称：phase
- 地址：${ADDRESS}
- 传输方式：Streamable HTTP，不是 SSE，也不是本地命令
- 认证：OAuth，自动发现、动态注册，不需要 API Key、Client ID 或请求头
- VS Code 的远程窗口（SSH、WSL）登录不了，要在本机窗口操作

步骤：
1. 先看你现有的 MCP 配置，不要输出里面的密钥，也不要改动其他服务器：
   - 已有上面的地址（末尾多一个 / 也算）：直接用，不要重复添加。只有带 Authorization 请求头的要移除后重新添加，那是已失效的旧版。
   - 没有这个地址：按你这个客户端的官方方式，添加到用户级（全局）配置。名称 phase 已被别的地址占用时，保留它，这次改用 phase-lab。
2. 已经能调用它的 my_profile 工具，就跳过这步。否则发起 OAuth 登录，我会在浏览器里点「授权」。只能由我操作时，直接告诉我点哪里或输入什么。Claude Code 就是这样，要我另开一个终端窗口运行 claude mcp login phase（名称换了就跟着换）。
3. 登录好后调用 my_profile，告诉我连上的是谁。要重启或新开对话才能用时，给我一句到时候可以直接发的话。`
// What to do, what to copy. One command at a time: the Windows command prompt drops the lines pasted behind the first.
const TOOLS = {
  prompt: { name: '让 AI 配置', steps: [['粘贴给 Cursor、VS Code、Codex 等 AI 工具，浏览器打开后点「授权」', PROMPT]] },
  codex: { name: 'Codex', steps: [['在终端运行，浏览器打开后点「授权」', `codex mcp add phase --url ${ADDRESS}`]] },
  claude: { name: 'Claude Code', steps: [
    ['在终端运行', `claude mcp add --scope user --transport http phase ${ADDRESS}`],
    ['再运行这条，浏览器打开后点「授权」', 'claude mcp login phase'],
    ['提示 phase 已存在时，原来的不要了就运行这条，再从头来。还要用，就把上面的 phase 换个名字', 'claude mcp remove --scope user phase'],
  ] },
  desktop: { name: 'ChatGPT 桌面端', steps: [['', ADDRESS]] },
} as const
const picked = ref<keyof typeof TOOLS>('prompt')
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
          <pre tabindex="0" :aria-label="{ prompt: '提示词', desktop: '地址' }[picked as string] ?? '命令'">{{ copy }}</pre>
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
