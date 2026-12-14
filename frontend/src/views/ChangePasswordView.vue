<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ApiError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import { postAuthTarget } from '@/router/post-auth'
import icon from '@/assets/phase-icon.png'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const form = reactive({ old: '', next: '', confirm: '' })
const errors = ref<string[]>([])
const loading = ref(false)
const uncertain = ref(false)

function leave() {
  return router.replace(postAuthTarget(router, route.query.next) ?? { name: 'workbench' })
}

// After a lost response only the first-login flag can tell us if a change is still required.
async function checkSession() {
  if (loading.value) return
  loading.value = true
  const id = auth.user?.id
  try {
    await auth.refreshSession()
  } catch {
    errors.value = ['暂时无法确认修改结果，请检查网络后再试。']
    return
  } finally {
    loading.value = false
  }
  if (!auth.user?.must_change_password) {
    await leave()
    return
  }
  uncertain.value = false
  if (auth.user.id !== id) {
    form.old = form.next = form.confirm = ''
    errors.value = ['当前登录的账号已更换，请确认账号后再操作。']
    return
  }
  errors.value = ['仍需修改初始密码，请确认后重新提交。']
}

async function submit() {
  if (loading.value || uncertain.value) return
  errors.value = []
  if (form.next !== form.confirm) {
    errors.value = ['两次输入的新密码不一致']
    return
  }
  loading.value = true
  try {
    await auth.changePassword(form.old, form.next)
  } catch (e) {
    if (e instanceof ApiError && e.status < 500) {
      errors.value = e.body.errors ? Object.values(e.body.errors).flat() : [e.message]
    } else {
      uncertain.value = !!auth.user?.must_change_password
      errors.value = [uncertain.value
        ? '未收到修改结果，请先检查登录状态。如果需要重新登录，请先试新密码。'
        : '未收到修改结果，下次登录请先试新密码。']
    }
    return
  } finally {
    loading.value = false
  }
  ElMessage.success('密码已修改')
  await leave()
}
</script>

<template>
  <div class="auth-page">
    <div class="auth-panel">
      <img class="auth-logo" :src="icon" alt="" />
      <h2>修改密码</h2>
      <p v-if="auth.user?.must_change_password" class="auth-sub">首次登录，请先修改初始密码。</p>
      <el-form label-position="top" size="large" @submit.prevent="submit">
        <el-form-item label="原密码">
          <el-input v-model="form.old" type="password" autocomplete="current-password" show-password :readonly="loading || uncertain" />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="form.next" type="password" autocomplete="new-password" show-password :readonly="loading || uncertain" />
        </el-form-item>
        <el-form-item label="确认新密码">
          <el-input v-model="form.confirm" type="password" autocomplete="new-password" show-password :readonly="loading || uncertain" />
        </el-form-item>
        <el-alert v-for="msg in errors" :key="msg" :title="msg" type="error" :closable="false" class="auth-alert" />
        <el-button v-if="uncertain" type="primary" :loading="loading" class="auth-submit" @click="checkSession">检查登录状态</el-button>
        <el-button v-else type="primary" native-type="submit" :loading="loading" class="auth-submit">确认修改</el-button>
      </el-form>
    </div>
  </div>
</template>
