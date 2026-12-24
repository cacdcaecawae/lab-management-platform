<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { authApi } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { useFieldErrors } from '@/utils/errors'
import FormDialog from '@/components/FormDialog.vue'
import { suggest } from '@/api/suggestions'
import AccountCard from './AccountCard.vue'
import type { Identity } from '@/api/types'
import { identitiesOf } from '@/utils/format'

// 个人信息 (DESIGN.md): who you are on top (click the picture to change it, saved at once), then the contact
// details you keep up to date yourself. Name, login name and role are set by managers in 成员 / ops in 系统管理.
const open = defineModel<boolean>({ required: true })
const auth = useAuthStore()
const form = reactive({
  phone: '', wechat: '', research_direction: '', identity: '' as Identity | '', enrollment_year: null as number | null,
})
const errors = useFieldErrors(Object.keys(form))
const saving = ref(false)
// the identities of one's own base role, as the server checks them
const identities = computed(() => identitiesOf(auth.user?.role ?? 'student'))

watch(
  open,
  (shown) => {
    if (!shown || !auth.user) return
    const { phone, wechat, research_direction, enrollment_year } = auth.user
    const identity = auth.user.identity in identities.value ? auth.user.identity : '' // an old one the role cannot have
    Object.assign(form, { phone, wechat, research_direction, identity, enrollment_year })
    errors.clear()
  },
  { immediate: true },
)

async function save() {
  saving.value = true
  try {
    const me = await authApi.updateMe({ ...form, enrollment_year: form.enrollment_year ?? null })
    // only what was saved here: a picture changed meanwhile came back in its own answer, possibly earlier
    const { phone, wechat, research_direction, identity, enrollment_year } = me
    auth.user = { ...(auth.user ?? me), phone, wechat, research_direction, identity, enrollment_year }
    ElMessage.success('已保存')
    open.value = false
  } catch (e) {
    errors.handle(e)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <!-- under <body>: on a phone it is opened from the drawer, which closes and would hide it with itself -->
  <FormDialog v-model="open" title="个人信息" size="sm" :loading="saving" append-to-body @submit="save">
    <template #before>
      <AccountCard class="head" :size="64" editable />
    </template>
    <div class="form-grid">
      <el-form-item label="邮箱">
        <span class="address">{{ auth.user?.email || '未绑定' }}</span>
        <router-link :to="{ name: 'security' }" @click="open = false">账号与安全</router-link>
      </el-form-item>
      <el-form-item label="电话" :error="errors.fe('phone')">
        <el-input v-model="form.phone" type="tel" autocomplete="tel" />
      </el-form-item>
      <el-form-item label="微信号" :error="errors.fe('wechat')">
        <el-input v-model="form.wechat" />
      </el-form-item>
      <el-form-item label="研究方向" :error="errors.fe('research_direction')">
        <el-autocomplete v-model="form.research_direction" :fetch-suggestions="auth.showModule('members') ? suggest('member.research_direction') : []" />
      </el-form-item>
      <template v-if="auth.user?.group">
        <el-form-item v-if="auth.user.role !== 'other'" label="身份" :error="errors.fe('identity')">
          <el-select v-model="form.identity" placeholder="未填" clearable value-on-clear="">
            <el-option v-for="(label, value) in identities" :key="value" :label="label" :value="value" />
          </el-select>
        </el-form-item>
        <el-form-item label="入学年份" :error="errors.fe('enrollment_year')">
          <el-input-number v-model="form.enrollment_year" :min="1950" :max="2100" :controls="false" placeholder="如 2024" />
        </el-form-item>
      </template>
    </div>
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
  </FormDialog>
</template>

<style scoped>
.address { margin-right: 12px; overflow-wrap: anywhere; }
.head {
  margin-bottom: 20px;
  padding-bottom: 20px;
  border-bottom: 1px solid var(--lab-border);
}
</style>
