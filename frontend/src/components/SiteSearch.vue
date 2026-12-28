<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Search } from '@element-plus/icons-vue'
import { searchSite, type SearchGroup } from '@/api/search'
import IconButton from '@/components/IconButton.vue'

const route = useRoute()
const router = useRouter()
const root = ref<HTMLElement>()
const open = ref(false)
const input = ref<HTMLInputElement>()
const query = ref('')
const groups = ref<SearchGroup[]>([])
const status = ref('')
let generation = 0
let timer: ReturnType<typeof setTimeout> | undefined

// ↑ / ↓ move through the results, Enter opens the one marked (the input stays focused: a combobox and its listbox).
const flat = computed(() => groups.value.flatMap((g) => g.items.map((item) => ({ ...item, key: `${g.module}-${item.id}` }))))
const active = ref(-1)
function move(step: number) {
  const count = flat.value.length
  if (!count) return
  if (active.value === -1) active.value = step > 0 ? 0 : count - 1
  else active.value = (active.value + step + count) % count
  void nextTick(() => document.getElementById(`search-${flat.value[active.value]!.key}`)?.scrollIntoView({ block: 'nearest' }))
}
function enter() {
  const item = flat.value[active.value]
  if (!item) return search()
  close()
  void router.push(item.link)
}

function reset() {
  clearTimeout(timer)
  ++generation
  groups.value = []
  status.value = ''
  active.value = -1
}

function close() {
  open.value = false
  reset()
  query.value = ''
}

async function launch() {
  open.value = true
  await nextTick()
  input.value?.focus()
}

async function search() {
  reset()
  const current = generation
  const q = query.value.trim()
  const length = Array.from(q).length
  if (length < 2 || length > 100) return
  status.value = '搜索中…'
  try {
    const result = await searchSite(q)
    if (current === generation) {
      groups.value = result
      status.value = result.length ? '' : '没有找到结果'
    }
  } catch {
    if (current === generation) status.value = '搜索失败，请重试'
  }
}

watch(query, () => {
  reset()
  if (open.value) timer = setTimeout(search, 300)
}, { flush: 'sync' })
watch(() => route.fullPath, close)

function shortcut(event: KeyboardEvent) {
  if (open.value && event.key === 'Escape') {
    event.preventDefault()
    close()
    return
  }
  if (event.defaultPrevented || event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey || event.isComposing
    || (event.target instanceof HTMLElement && event.target.closest('input,textarea,select,[contenteditable]'))) return
  // The sidebar and the phone drawer each have a search button: only the one on screen answers.
  if (!root.value?.offsetParent) return
  event.preventDefault()
  void launch()
}
onMounted(() => window.addEventListener('keydown', shortcut))
onBeforeUnmount(() => {
  reset()
  window.removeEventListener('keydown', shortcut)
})
</script>

<template>
  <div ref="root" class="site-search" @keydown.esc.stop="close">
    <IconButton :icon="Search" label="全站搜索" aria-keyshortcuts="/" :aria-expanded="open" @click="open ? close() : launch()" />
    <!-- Teleported to body so the sidebar's sticky stacking context (z-index: 20) never traps the mask under page overlays. -->
    <Teleport to="body">
      <div v-if="open" class="search-mask" @click.self="close" @keydown.esc.stop="close">
        <section class="search-panel" role="dialog" aria-label="全站搜索">
          <form role="search" class="search-box" @submit.prevent="enter">
            <el-icon><Search /></el-icon>
            <input
              ref="input"
              v-model="query"
              type="search"
              role="combobox"
              aria-label="搜索关键词"
              aria-autocomplete="list"
              aria-controls="search-results"
              :aria-expanded="groups.length > 0"
              :aria-activedescendant="flat[active] ? `search-${flat[active]!.key}` : undefined"
              placeholder="输入关键词，至少 2 个字"
              @keydown.down.prevent="move(1)"
              @keydown.up.prevent="move(-1)"
            />
            <button type="button" class="dismiss" aria-label="关闭搜索" @click="close">
              <span>Esc</span><span>取消</span>
            </button>
          </form>
          <div v-if="status || groups.length" class="search-results">
            <p v-if="status" role="status" class="search-status">{{ status }}</p>
            <div id="search-results" role="listbox" aria-label="搜索结果">
              <div v-for="group in groups" :key="group.module" role="group" :aria-label="group.label">
                <h3>{{ group.label }}</h3>
                <ul>
                  <li
                    v-for="item in group.items"
                    :id="`search-${group.module}-${item.id}`"
                    :key="item.id"
                    role="option"
                    :aria-selected="flat[active]?.key === `${group.module}-${item.id}`"
                    :class="{ active: flat[active]?.key === `${group.module}-${item.id}` }"
                  >
                    <RouterLink :to="item.link" tabindex="-1" @click="close">
                      <span>{{ item.title }}</span>
                      <small v-if="item.subtitle">{{ item.subtitle }}</small>
                    </RouterLink>
                  </li>
                </ul>
              </div>
            </div>
          </div>
        </section>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.site-search { display: flex; }
.dismiss {
  padding: 4px 7px;
  border: 1px solid var(--lab-border);
  border-radius: var(--lab-radius-sm);
  background: var(--lab-bg-subtle);
  font-size: var(--lab-caption);
  color: var(--lab-text-3);
  cursor: pointer;
}
.dismiss:hover { background: var(--lab-bg-hover); color: var(--lab-text); }
.dismiss span:last-child { display: none; }
@media (max-width: 768px) {
  .dismiss span:first-child { display: none; }
  .dismiss { padding: 8px 0 8px 8px; border: none; background: transparent; color: var(--lab-link); }
  .dismiss span:last-child { display: block; font-size: var(--lab-subhead); }
}
.search-mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding: 12vh 16px 0;
  background: var(--el-overlay-color-lighter);
  backdrop-filter: blur(3px);
}
.search-panel {
  display: flex;
  flex-direction: column;
  width: min(600px, 100%);
  max-height: 70vh;
  max-height: 70dvh;
  overflow: hidden;
  border-radius: var(--lab-radius-lg);
  background: var(--lab-bg-card);
  box-shadow: var(--el-box-shadow);
}
.search-box {
  flex: none;
  display: flex;
  align-items: center;
  gap: 10px;
  height: 52px;
  padding: 0 16px;
  color: var(--lab-text-3);
  font-size: var(--el-font-size-large);
}
.search-box input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--lab-text);
  font: inherit;
  font-size: var(--lab-heading);
}
.search-results {
  overflow: auto;
  padding: 0 8px 10px;
  overscroll-behavior: contain;
  border-top: 1px solid var(--lab-border);
}
.search-status {
  margin: 12px 8px;
  color: var(--lab-text-3);
}
[role="group"] + [role="group"] {
  border-top: 1px solid var(--lab-border);
  margin-top: 8px;
}
h3 {
  margin: 12px 10px 4px;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
  font-weight: 600;
}
ul {
  margin: 0;
  padding: 0;
  list-style: none;
}
a {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 10px;
  border-radius: var(--lab-radius);
  color: var(--lab-text);
  overflow-wrap: anywhere;
}
a:hover,
a:focus-visible,
.active a {
  background: var(--lab-selected-bg);
  color: var(--lab-selected-fg);
  text-decoration: none;
}
small {
  max-width: 48%;
  text-align: right;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
}
</style>
