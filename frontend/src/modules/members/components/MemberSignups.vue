<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox, type InputInstance } from 'element-plus'
import { membersApi } from '@/modules/members/api'
import type { PendingMember } from '@/api/types'
import { showError } from '@/utils/errors'
import { formatTime } from '@/utils/format'
import PageToolbar from '@/components/PageToolbar.vue'
import { CopyDocument, RefreshRight } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'

// For managers: the group's registration link and the applications waiting for approval.
const emit = defineEmits<{ approved: [] }>()
const signup = ref<Awaited<ReturnType<typeof membersApi.signup>> | null>(null)
const loadingLink = ref(false)
const changingLink = ref(false)
const pending = ref<PendingMember[]>([])
const selected = ref<PendingMember[]>([])
const pendingFailed = ref(false)
const loadingPending = ref(false)
const reviewing = ref(false)
const linkInput = ref<InputInstance>()
const link = computed(() => signup.value?.code ? `${location.origin}/register?code=${signup.value.code}` : '')

async function loadLink() {
  if (loadingLink.value) return
  loadingLink.value = true
  signup.value = null
  try {
    signup.value = await membersApi.signup()
  } catch (e) {
    showError(e)
  } finally {
    loadingLink.value = false
  }
}

async function loadPending() {
  if (loadingPending.value) return
  loadingPending.value = true
  try {
    pending.value = await membersApi.pending()
    pendingFailed.value = false
  } catch (e) {
    pending.value = []
    pendingFailed.value = true
    showError(e)
  } finally {
    selected.value = []
    loadingPending.value = false
  }
}

onMounted(() => {
  void loadLink()
  void loadPending()
})

async function confirmed(message: string, title: string) {
  try {
    await ElMessageBox.confirm(message, title, { type: 'warning' })
    return true
  } catch {
    return false
  }
}

async function setOpen(open: boolean, ask = '') {
  if (!signup.value || changingLink.value) return
  const seen = signup.value.version
  changingLink.value = true
  try {
    if (ask && !(await confirmed(ask, '学生注册'))) return
    try {
      signup.value = await membersApi.setSignup(open, seen)
      ElMessage.success(open ? '已生成新的注册链接' : '已关闭学生注册，旧链接失效')
    } catch (e) {
      showError(e)
      // Another manager may have changed it, or a successful write lost its response.
      await loadLink()
    }
  } finally {
    changingLink.value = false
  }
}

async function copy() {
  if (!link.value || changingLink.value) return
  try {
    await navigator.clipboard.writeText(link.value)
  } catch {
    // Plain HTTP pages have no clipboard API: select the text and fall back to the old copy command.
    linkInput.value?.select()
    if (!document.execCommand('copy')) {
      ElMessage.warning('浏览器不允许自动复制，链接已选中，请按 Ctrl+C 复制')
      return
    }
  }
  ElMessage.success('已复制，发到课题组的群里')
}

async function decide(approve: boolean, rows: PendingMember[], ask = '') {
  if (!rows.length || reviewing.value || loadingPending.value) return
  const ids = rows.map((r) => r.id)
  reviewing.value = true
  try {
    if (ask && !(await confirmed(ask, approve ? '通过申请' : '拒绝申请'))) return
    try {
      const { count } = await (approve ? membersApi.approve : membersApi.reject)(ids)
      if (count !== ids.length) ElMessage.warning(`申请已变化，本次${approve ? '通过' : '拒绝'} ${count} 人，请核对名单`)
      else ElMessage.success(approve ? `已通过 ${count} 人，现在可以登录了` : `已拒绝 ${count} 人`)
    } catch (e) {
      showError(e)
    }
    if (approve) emit('approved')
    await loadPending()
  } finally {
    reviewing.value = false
  }
}
</script>

<template>
  <el-card class="card">
    <PageToolbar>
      <el-switch
        :model-value="!!link"
        :disabled="!signup || changingLink"
        :loading="loadingLink"
        active-text="允许学生用链接注册"
        aria-label="允许学生用链接注册"
        @change="(on) => setOpen(!!on, on ? '' : '关闭后，已经发出去的链接都会失效。确定关闭？')"
      />
      <el-button v-if="!signup && !loadingLink" link type="primary" @click="loadLink">重新读取注册链接</el-button>
      <template v-if="link">
        <!-- as wide as the link (monospace, so 1ch per character), the copy / regenerate icons right after it -->
        <el-input
          ref="linkInput"
          :model-value="link"
          :disabled="changingLink"
          readonly
          aria-label="注册链接"
          class="signup-link"
          :style="{ width: `calc(${link.length}ch + 24px)` }"
          @focus="linkInput?.select()"
        />
        <IconButton :disabled="changingLink" :icon="CopyDocument" label="复制链接" @click="copy" />
        <IconButton :disabled="changingLink" :icon="RefreshRight" label="换一个链接" @click="setOpen(true, '换一个链接后，旧链接失效。确定更换？')" />
      </template>
    </PageToolbar>
    <el-button v-if="pendingFailed" link type="primary" :loading="loadingPending" @click="loadPending">重新读取待审核名单</el-button>
    <template v-if="pending.length">
      <h3>待审核（{{ pending.length }}）</h3>
      <el-table v-loading="reviewing" empty-text="暂无待审核的申请" :data="pending" @selection-change="(rows: PendingMember[]) => (selected = rows)">
        <el-table-column type="selection" width="48" />
        <el-table-column prop="name" label="姓名" min-width="100" />
        <el-table-column prop="username" label="学号" min-width="120" />
        <el-table-column prop="email" label="邮箱" min-width="160" />
        <el-table-column label="申请时间" min-width="140">
          <template #default="{ row }">{{ formatTime(row.date_joined) }}</template>
        </el-table-column>
      </el-table>
      <PageToolbar>
        <el-button type="primary" :disabled="reviewing || !selected.length" @click="decide(true, selected)">通过</el-button>
        <el-button
          type="danger"
          :disabled="reviewing || !selected.length"
          @click="decide(false, selected, `拒绝后这 ${selected.length} 个申请会被删除，对方可以重新申请。确定拒绝？`)"
        >
          拒绝
        </el-button>
        <el-button :disabled="reviewing" @click="decide(true, pending, `通过全部 ${pending.length} 个申请？请先核对学号和姓名。`)">全部通过</el-button>
      </PageToolbar>
    </template>
  </el-card>
</template>

<style scoped>
/* monospace on the box too, so the width's ch is the text's character width */
.signup-link,
.signup-link :deep(.el-input__inner) {
  max-width: 100%;
  font-family: var(--lab-mono);
  color: var(--lab-text-2);
}
</style>
