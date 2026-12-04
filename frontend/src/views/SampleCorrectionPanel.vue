<template>
  <section class="pickup-panel" data-testid="correction-panel">
    <h3>更正样本</h3>
    <p class="panel-desc">
      质检更正样本后，覆盖该样本的候选提货凭据失效、预核回执解除；
      解除通知先在途，送达采购工作台后对应订单留待重新核验。
    </p>
    <form class="filter-bar" @submit.prevent="submit">
      <label class="filter-item">
        <span>样本编号</span>
        <input v-model="form.样本编号" data-testid="correct-sample" placeholder="如 SAMP-001" required />
      </label>
      <label class="filter-item">
        <span>更正说明</span>
        <input v-model="form.更正说明" data-testid="correct-note" placeholder="如 农残复检临界，原样本结果作废" required />
      </label>
      <label class="filter-item">
        <span>负责人</span>
        <input v-model="form.负责人" data-testid="correct-operator" />
      </label>
      <button class="btn primary" data-testid="correct-submit" type="submit" :disabled="submitting">
        {{ submitting ? '提交中…' : '更正样本' }}
      </button>
    </form>
    <p v-if="message" :class="{ 'error-text': isError }" data-testid="correct-result">{{ message }}</p>
  </section>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'

import { correctSample } from '@/api/pickup'

const emit = defineEmits<{ changed: [] }>()

const form = reactive({ 样本编号: '', 更正说明: '', 负责人: '质检员-刘芳' })
const message = ref('')
const isError = ref(false)
const submitting = ref(false)

async function submit() {
  submitting.value = true
  message.value = ''
  isError.value = false
  try {
    const result = await correctSample(
      form.样本编号.trim(),
      form.更正说明.trim(),
      form.负责人.trim(),
    )
    message.value = result.message
    isError.value = !result.ok
    if (result.ok) emit('changed')
  } catch (error) {
    message.value = error instanceof Error ? error.message : '更正失败'
    isError.value = true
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
</style>
