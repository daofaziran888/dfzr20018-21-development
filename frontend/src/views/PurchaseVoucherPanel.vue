<template>
  <section class="pickup-panel" data-testid="purchase-voucher-panel">
    <h3>提货凭据与预核回执</h3>
    <p class="panel-desc">
      订单下达时消费候选提货凭据；回执仅针对同一采购单和所选实际数量，重复确认不增加第二份提货量。
      质检更正样本的通知送达采购工作台后，该笔留待重新核验。
    </p>

    <form class="filter-bar" @submit.prevent="loadContext">
      <label class="filter-item">
        <span>采购单号</span>
        <input
          v-model="orderNo"
          list="purchase-order-list"
          data-testid="ctx-order"
          placeholder="如 PURC-001"
          required
        />
        <datalist id="purchase-order-list">
          <option v-for="item in orderOptions" :key="item" :value="item" />
        </datalist>
      </label>
      <button class="btn primary" data-testid="ctx-load" type="submit" :disabled="loading">
        {{ loading ? '读取中…' : '查看凭据与回执' }}
      </button>
    </form>

    <template v-if="context">
      <dl class="ctx-grid" data-testid="order-context">
        <dt>订单状态</dt>
        <dd>{{ context.订单状态 }}</dd>
        <dt>关联仓储批次</dt>
        <dd>{{ context.关联仓储批次 || '—' }}</dd>
        <dt>关联提货凭据</dt>
        <dd>{{ context.关联提货凭据 || '—' }}</dd>
        <dt>核验状态</dt>
        <dd>
          <span class="badge" :data-state="context.核验状态 || '未核验'">
            {{ context.核验状态 || '未核验' }}
          </span>
        </dd>
        <template v-if="context.回执">
          <dt>预核回执</dt>
          <dd>
            {{ context.回执.回执编号 }}（{{ context.回执.状态 }}，锁定 {{ context.回执.锁定数量 }}，
            签发 {{ context.回执.签发时间 }}）
          </dd>
          <template v-if="context.回执.解除原因">
            <dt>解除原因</dt>
            <dd class="error-text">{{ context.回执.解除原因 }}</dd>
          </template>
        </template>
        <template v-if="context.回执证据">
          <dt>回执证据</dt>
          <dd data-testid="receipt-evidence">
            {{ context.回执证据.说明 }}（报告 {{ context.回执证据.报告编号 }} /
            样本 {{ context.回执证据.报告样本 }} / 签发 {{ context.回执证据.签发时间 }}）
          </dd>
        </template>
      </dl>

      <div class="page-actions">
        <button
          v-if="context.快照编号"
          class="btn"
          data-testid="reopen"
          type="button"
          @click="reopen"
        >
          重新打开旧候选
        </button>
      </div>

      <div v-if="reopenResult" class="reopen-box" data-testid="reopen-result">
        <p class="snapshot-line">{{ reopenResult.说明 }}</p>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>凭据编号</th>
                <th>批次编号</th>
                <th>凭据状态</th>
                <th>当前有效</th>
                <th>失效说明</th>
                <th>标记</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in reopenResult.候选"
                :key="item.凭据编号"
                :data-original="item.凭据编号 === reopenResult.原选凭据 ? 'true' : undefined"
              >
                <td>{{ item.凭据编号 }}</td>
                <td>{{ item.批次编号 }}</td>
                <td>{{ item.状态 }}</td>
                <td>{{ item.当前有效 ? '是' : '否' }}</td>
                <td>{{ item.失效说明 || '—' }}</td>
                <td>{{ item.凭据编号 === reopenResult.原选凭据 ? '原选（保留）' : '' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <form v-if="context.凭据" class="filter-bar reselect-bar" @submit.prevent="reselect">
        <span class="panel-desc">
          另选批次（不另选则订单始终绑定原凭据，新补齐数据的批次不会自动进入订单）：
        </span>
        <label class="filter-item">
          <span>结果快照</span>
          <input v-model="reselectForm.快照编号" data-testid="reselect-snap" required />
        </label>
        <label class="filter-item">
          <span>新凭据编号</span>
          <input v-model="reselectForm.凭据编号" data-testid="reselect-voucher" required />
        </label>
        <label class="filter-item">
          <span>申请数量</span>
          <input v-model.number="reselectForm.申请数量" type="number" min="1" required />
        </label>
        <button class="btn" data-testid="reselect" type="submit">另选此批</button>
      </form>

      <div class="message-box">
        <h4>采购工作台通知</h4>
        <p v-if="!context.消息.length" class="panel-desc">暂无通知</p>
        <ul v-else>
          <li v-for="msg in context.消息" :key="msg.消息编号" :data-testid="`msg-${msg.消息编号}`">
            <span class="badge" :data-state="msg.状态">{{ msg.状态 }}</span>
            <span class="msg-content">{{ msg.内容 }}</span>
            <button
              v-if="msg.状态 === '在途'"
              class="link"
              type="button"
              :data-testid="`deliver-${msg.消息编号}`"
              @click="deliver(msg.消息编号)"
            >
              接收
            </button>
            <span v-else class="msg-time">送达 {{ msg.送达时间 }}</span>
          </li>
        </ul>
      </div>
    </template>
    <p v-if="errorMessage" class="error-text" data-testid="ctx-error">{{ errorMessage }}</p>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  deliverMessage,
  orderContext,
  reopenSearch,
  reselectBatch,
  type OrderContext,
  type ReopenResult,
} from '@/api/pickup'

const emit = defineEmits<{ changed: [] }>()

const orderNo = ref('')
const orderOptions = ref<string[]>([])
const context = ref<OrderContext | null>(null)
const reopenResult = ref<ReopenResult | null>(null)
const errorMessage = ref('')
const loading = ref(false)
const reselectForm = reactive({ 快照编号: '', 凭据编号: '', 申请数量: 1 })

onMounted(async () => {
  try {
    const result = await listEntries('purchase')
    orderOptions.value = result.items
      .map((row) => String(row['登记编号'] ?? ''))
      .filter(Boolean)
  } catch {
    orderOptions.value = []
  }
})

async function loadContext() {
  loading.value = true
  errorMessage.value = ''
  reopenResult.value = null
  try {
    context.value = await orderContext(orderNo.value.trim())
    reselectForm.快照编号 = context.value.快照编号
  } catch (error) {
    context.value = null
    errorMessage.value = error instanceof Error ? error.message : '读取失败'
  } finally {
    loading.value = false
  }
}

async function reopen() {
  if (!context.value?.快照编号) return
  errorMessage.value = ''
  try {
    reopenResult.value = await reopenSearch(context.value.快照编号)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '重开旧候选失败'
  }
}

async function reselect() {
  errorMessage.value = ''
  try {
    const result = await reselectBatch(
      orderNo.value.trim(),
      reselectForm.快照编号.trim(),
      reselectForm.凭据编号.trim(),
      Number(reselectForm.申请数量),
    )
    if (!result.ok) {
      errorMessage.value = result.message
      return
    }
    await loadContext()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '另选失败'
  }
}

async function deliver(messageId: string) {
  errorMessage.value = ''
  try {
    const result = await deliverMessage(messageId)
    if (!result.ok) {
      errorMessage.value = result.message
      return
    }
    await loadContext()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '接收失败'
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
.ctx-grid {
  display: grid;
  grid-template-columns: 140px 1fr;
  gap: 6px 12px;
  margin: 12px 0;
}
.ctx-grid dt {
  color: var(--muted);
  font-size: 12px;
}
.ctx-grid dd {
  margin: 0;
  font-size: 13px;
}
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  background: #e6ede7;
  font-size: 12px;
}
.badge[data-state='待重新核验'] {
  background: #fde8e8;
  color: #b42318;
}
.badge[data-state='在途'] {
  background: #fef3c7;
  color: #92400e;
}
.snapshot-line {
  font-size: 12px;
  color: var(--muted);
  margin: 10px 0;
}
.reopen-box {
  margin: 12px 0;
}
.reselect-bar {
  margin-top: 12px;
}
.message-box {
  margin-top: 14px;
  border-top: 1px solid var(--border);
  padding-top: 10px;
}
.message-box h4 {
  margin: 0 0 8px;
}
.message-box ul {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.message-box li {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}
.msg-content {
  flex: 1;
}
.msg-time {
  color: var(--muted);
  font-size: 12px;
}
tr[data-original] td {
  background: #fff8e6;
}
</style>
