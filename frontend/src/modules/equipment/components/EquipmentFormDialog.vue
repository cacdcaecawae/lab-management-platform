<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { ApiError } from '@/api/client'
import { equipmentApi } from '../api'
import { membersApi } from '@/modules/members/api'
import { loadOptions } from '@/composables/useOptions'
import { purchasesApi } from '@/modules/procurement/api'
import type { Equipment, EquipmentStatus, EquipmentWrite, PurchaseRef, UserBrief } from '@/api/types'
import { EQUIPMENT_STATUSES, STATUS, mergeById } from '@/utils/format'
import { showError, useFieldErrors } from '@/utils/errors'
import { confirmSkippedLinks } from '@/utils/confirmLinks'
import { suggest } from '@/api/suggestions'
import { useRemoteOptions } from '@/composables/useRemoteOptions'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { useAuthStore } from '@/stores/auth'
import FormDialog from '@/components/FormDialog.vue'

const visible = defineModel<boolean>({ required: true })
const auth = useAuthStore()
const enabled = computed(() => auth.showModule('equipment'))
// initial: a new device from an arrived purchase request (its 登记为设备 button): the name and the request preset
const props = defineProps<{ equipment?: Equipment | null; initial?: { name: string; purchase: PurchaseRef } }>()
// stale: the status changed since the form opened; the dialog closed and the page should reload.
const emit = defineEmits<{ saved: [equipment: Equipment]; stale: [] }>()

const blank: EquipmentWrite = {
  code: '', name: '', model: '', category: '', location: '', custodian_id: null,
  status: 'available', purchase_date: null, calibration_due: null, notes: '', purchase_id: null,
}
const form = reactive<EquipmentWrite>({ ...blank })
// What the form showed when it opened. An edit sends only the fields that differ, so an untouched status
// cannot overwrite a "needs_check" set by an abnormal report while the dialog was open (F1).
let opened: EquipmentWrite = { ...blank }
const { markSaved } = useUnsavedGuard(form, () => visible.value)
const errors = useFieldErrors(Object.keys(blank))
const saving = ref(false)
const members = ref<UserBrief[]>([])
const options = computed(() => mergeById(members.value, [props.equipment?.custodian]))
// Arrived purchase requests (managers open this form, and they see the group's requests).
type PurchaseOption = PurchaseRef & { purpose?: string }
const arrived = useRemoteOptions<PurchaseOption>((search) => purchasesApi.list({ status: 'arrived', search, page_size: 20 }), false)
const purchaseOptions = computed(() => arrived.options([form.purchase_id, props.equipment?.purchase, props.initial?.purchase]))
let optionsLoaded = false

watch(visible, async (v) => {
  if (!v) return
  const e = props.equipment
  Object.assign(form, blank, e && {
    code: e.code, name: e.name, model: e.model, category: e.category, location: e.location,
    custodian_id: e.custodian?.id ?? null, status: e.status, purchase_date: e.purchase_date,
    calibration_due: e.calibration_due, notes: e.notes, purchase_id: e.purchase?.id ?? null,
  }, !e && props.initial && { name: props.initial.name, purchase_id: props.initial.purchase.id })
  opened = { ...form }
  markSaved()
  errors.clear()
  if (auth.showModule('purchases')) arrived.search()
  if (optionsLoaded) return
  try {
    members.value = await loadOptions(membersApi.options({ is_active: true, page_size: 100 }))
    optionsLoaded = true
  } catch (e) {
    showError(e)
  }
}, { immediate: true }) // a page may mount it open (登记为设备 from a purchase request)

// A cleared select or date picker gives undefined, which JSON drops; send null so the field is really cleared.
const value = (k: keyof EquipmentWrite) => form[k] ?? null

async function save() {
  if (!enabled.value || saving.value) return
  const e = props.equipment
  const keys = (Object.keys(blank) as (keyof EquipmentWrite)[]).filter((k) => !e || value(k) !== (opened[k] ?? null))
  if (!keys.length) {
    visible.value = false // nothing changed: no request
    return
  }
  const body = Object.fromEntries(keys.map((k) => [k, value(k)])) as Partial<EquipmentWrite>
  saving.value = true
  try {
    if (!auth.showModule('purchases')) {
      if ('purchase_id' in body && (e || body.purchase_id) && !await confirmSkippedLinks('采购申请', '保存')) return
      delete body.purchase_id
      if (!Object.keys(body).length) {
        visible.value = false
        return
      }
    }
    if (!visible.value || !enabled.value) return
    const saved = e
      ? // A status change says which status it was decided on, so the server refuses it if that moved (R1).
        await equipmentApi.update(e.id, keys.includes('status') ? { ...body, status_seen: opened.status } : body)
      : await equipmentApi.create(body as EquipmentWrite)
    markSaved() // the parent may navigate right away, before v-model closes this dialog
    emit('saved', saved)
    visible.value = false
  } catch (err) {
    if (err instanceof ApiError && err.body.code === 'stale_status') {
      ElMessage.warning(err.message)
      visible.value = false
      emit('stale')
    } else errors.handle(err)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <FormDialog v-model="visible" :title="equipment ? '编辑设备' : '新建设备'" :loading="saving"
    :disabled="!enabled" @submit="save">
    <el-alert v-if="!enabled" type="warning" :closable="false" title="设备功能已关闭，暂不能保存。" />
    <div class="form-grid">
      <el-form-item label="设备编号" :error="errors.fe('code')" required>
        <el-input v-model="form.code" placeholder="如 UT-001" />
      </el-form-item>
      <el-form-item label="名称" :error="errors.fe('name')" required>
        <el-input v-model="form.name" />
      </el-form-item>
      <el-form-item label="型号" :error="errors.fe('model')">
        <el-input v-model="form.model" />
      </el-form-item>
      <el-form-item label="类别" :error="errors.fe('category')">
        <el-autocomplete v-model="form.category" :fetch-suggestions="enabled ? suggest('equipment.category') : []" placeholder="如 探伤仪、探头" />
      </el-form-item>
      <el-form-item label="存放位置" :error="errors.fe('location')">
        <el-autocomplete v-model="form.location" :fetch-suggestions="enabled ? suggest('equipment.location') : []" />
      </el-form-item>
      <el-form-item label="保管人" :error="errors.fe('custodian_id')">
        <el-select v-model="form.custodian_id" filterable clearable placeholder="选择保管人">
          <el-option v-for="m in options" :key="m.id" :label="m.name" :value="m.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="购置日期" :error="errors.fe('purchase_date')">
        <el-date-picker v-model="form.purchase_date" type="date" value-format="YYYY-MM-DD" />
      </el-form-item>
      <el-form-item label="下次校准日期" :error="errors.fe('calibration_due')">
        <el-date-picker v-model="form.calibration_due" type="date" value-format="YYYY-MM-DD" />
      </el-form-item>
      <el-form-item v-if="auth.showModule('purchases')" label="采购申请（已到货）" :error="errors.fe('purchase_id')" class="span-all">
        <el-select v-model="form.purchase_id" filterable remote :remote-method="arrived.search" :loading="arrived.loading.value" clearable placeholder="可不选，可搜编号、用途">
          <el-option v-for="p in purchaseOptions" :key="p.id" :label="p.purpose ? `${p.code} ${p.purpose}` : p.code" :value="p.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="状态" :error="errors.fe('status')" class="span-all">
        <el-radio-group v-model="form.status">
          <el-radio v-for="s in EQUIPMENT_STATUSES" :key="s" :value="s as EquipmentStatus">{{ STATUS[s].label }}</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item label="备注" :error="errors.fe('notes')" class="span-all">
        <el-input v-model="form.notes" type="textarea" :autosize="{ minRows: 2 }" />
      </el-form-item>
    </div>
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
  </FormDialog>
</template>
