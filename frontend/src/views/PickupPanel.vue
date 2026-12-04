<template>
  <section class="pickup-panel" data-testid="pickup-panel">
    <h3>按样本筛选可提库存</h3>
    <p class="panel-desc">
      按覆盖实物的样本检索可提批次：同品种、同标准而样本不同的检测报告不能借给他批。
      每次筛选生成一份结果快照，翻页共用同一次结果依据；之后补齐数据的批次需重新筛选才会出现。
    </p>

    <form class="filter-bar" @submit.prevent="search">
      <label class="filter-item">
        <span>样本编号</span>
        <input v-model="filters.样本编号" data-testid="pickup-filter-样本编号" placeholder="如 SAMP-001" />
      </label>
      <label class="filter-item">
        <span>药材品种</span>
        <input v-model="filters.药材品种" placeholder="如 党参" />
      </label>
      <label class="filter-item">
        <span>检测标准</span>
        <input v-model="filters.检测标准" placeholder="如 中国药典" />
      </label>
      <label class="filter-item">
        <span>每页条数</span>
        <select v-model.number="size" data-testid="pickup-size">
          <option :value="1">1</option>
          <option :value="2">2</option>
          <option :value="5">5</option>
          <option :value="10">10</option>
        </select>
      </label>
      <button class="btn primary" data-testid="pickup-search" type="submit" :disabled="loading">
        {{ loading ? '筛选中…' : '筛选可提库存' }}
      </button>
    </form>

    <template v-if="snapshotId">
      <p class="snapshot-line" data-testid="snapshot-line">
        结果依据：快照 {{ snapshotId }}（跨页共用同一次筛选结果）
      </p>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>凭据编号</th>
              <th>批次编号</th>
              <th>药材品种</th>
              <th>检测标准</th>
              <th>报告编号</th>
              <th>报告样本</th>
              <th>可提数量</th>
              <th>凭据状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in candidates" :key="item.凭据编号" :data-testid="`voucher-${item.凭据编号}`">
              <td>{{ item.凭据编号 }}</td>
              <td>{{ item.批次编号 }}</td>
              <td>{{ item.药材品种 || '—' }}</td>
              <td>{{ item.检测标准 }}</td>
              <td>{{ item.报告编号 }}</td>
              <td>{{ item.报告样本 }}</td>
              <td>{{ item.可提数量 }}</td>
              <td>{{ item.状态 }}</td>
              <td>
                <button
                  class="link"
                  type="button"
                  :data-testid="`select-${item.凭据编号}`"
                  @click="choose(item)"
                >
                  选定
                </button>
              </td>
            </tr>
            <tr v-if="!candidates.length">
              <td colspan="9" class="empty-state">当前条件下没有可提批次</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="pager">
        <button class="btn" type="button" :disabled="page <= 1" @click="goPage(page - 1)">上一页</button>
        <span>第 {{ page }} 页 / 共 {{ totalPages }} 页（{{ total }} 条候选提货凭据）</span>
        <button class="btn" type="button" :disabled="page >= totalPages" @click="goPage(page + 1)">下一页</button>
      </div>

      <form class="filter-bar" @submit.prevent="submit">
        <label class="filter-item">
          <span>凭据编号</span>
          <input v-model="selection.凭据编号" data-testid="selection-voucher" required />
        </label>
        <label class="filter-item">
          <span>采购单号</span>
          <input v-model="selection.采购单号" data-testid="selection-order" placeholder="如 PURC-004" required />
        </label>
        <label class="filter-item">
          <span>申请数量</span>
          <input v-model.number="selection.申请数量" data-testid="selection-qty" type="number" min="1" required />
        </label>
        <button class="btn primary" data-testid="submit-selection" type="submit" :disabled="submitting">
          {{ submitting ? '提交中…' : '提交所选实物' }}
        </button>
      </form>
      <p v-if="resultMessage" class="result-line" :class="{ 'error-text': resultError }" data-testid="selection-result">
        {{ resultMessage }}
      </p>
      <div v-if="receipt" class="receipt-card" data-testid="receipt-card">
        <strong>预核回执 {{ receipt.回执编号 }}</strong>
        <span>状态：{{ receipt.状态 }}</span>
        <span>采购单：{{ receipt.采购单号 }}</span>
        <span>批次：{{ receipt.批次编号 }}</span>
        <span>锁定数量：{{ receipt.锁定数量 }}</span>
        <span>签发时间：{{ receipt.签发时间 }}</span>
        <span>报告：{{ receipt.证据.报告编号 }}（样本 {{ receipt.证据.报告样本 }}）</span>
      </div>
    </template>
    <p v-else class="panel-desc">尚未筛选。请先设定条件生成结果快照，再分页查看候选提货凭据。</p>
  </section>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'

import {
  createSearch,
  listCandidates,
  submitSelection,
  type PickupReceipt,
  type PickupVoucher,
} from '@/api/pickup'

const emit = defineEmits<{ changed: [] }>()

const filters = reactive({ 样本编号: '', 药材品种: '', 检测标准: '' })
const size = ref(2)
const snapshotId = ref('')
const candidates = ref<PickupVoucher[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const submitting = ref(false)
const selection = reactive({ 凭据编号: '', 采购单号: '', 申请数量: 1 })
const receipt = ref<PickupReceipt | null>(null)
const resultMessage = ref('')
const resultError = ref(false)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / size.value)))

async function search() {
  loading.value = true
  resultMessage.value = ''
  resultError.value = false
  receipt.value = null
  try {
    const result = await createSearch({ ...filters }, size.value)
    snapshotId.value = result.快照编号
    candidates.value = result.items
    total.value = result.总数
    page.value = 1
  } catch (error) {
    resultMessage.value = error instanceof Error ? error.message : '筛选失败'
    resultError.value = true
  } finally {
    loading.value = false
  }
}

async function goPage(target: number) {
  if (!snapshotId.value) return
  loading.value = true
  try {
    const result = await listCandidates(snapshotId.value, target, size.value)
    candidates.value = result.items
    total.value = result.总数
    page.value = result.page
  } finally {
    loading.value = false
  }
}

function choose(item: PickupVoucher) {
  selection.凭据编号 = item.凭据编号
}

async function submit() {
  if (!snapshotId.value) return
  submitting.value = true
  resultMessage.value = ''
  resultError.value = false
  try {
    const result = await submitSelection(
      snapshotId.value,
      selection.凭据编号.trim(),
      selection.采购单号.trim(),
      Number(selection.申请数量),
    )
    resultMessage.value = result.message
    resultError.value = !result.ok
    if (result.ok && result.回执) {
      receipt.value = result.回执
      await goPage(page.value)
      emit('changed')
    }
  } catch (error) {
    resultMessage.value = error instanceof Error ? error.message : '提交失败'
    resultError.value = true
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.pickup-panel {
  margin-top: 18px;
  padding: 16px;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
}
.pickup-panel h3 {
  margin: 0 0 6px;
}
.panel-desc {
  color: var(--muted);
  font-size: 13px;
  margin: 4px 0 10px;
}
.snapshot-line {
  font-size: 12px;
  color: var(--muted);
  margin: 10px 0;
}
.pager {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 10px 0;
  font-size: 13px;
  color: var(--muted);
}
.result-line {
  font-size: 13px;
}
.receipt-card {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  padding: 12px;
  border: 1px solid #9eafa4;
  border-radius: 8px;
  background: #f4f9f4;
  font-size: 13px;
}
select {
  padding: 8px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  font: inherit;
}
</style>
