<template>
  <section class="page settings-page">
    <header class="page-head">
      <h1>设置</h1>
      <p v-if="status" class="stat-line"><strong>{{ status.book_count }}</strong> 本<span></span><strong>{{ status.folder_count }}</strong> 个目录</p>
    </header>

    <nav class="settings-nav" aria-label="设置分区">
      <button
        v-for="item in tabs"
        :key="item.id"
        type="button"
        :aria-selected="tab === item.id"
        @click="switchTab(item.id)"
      >
        {{ item.label }}
        <em v-if="item.id === 'nas' && status" class="settings-nav-dot" :data-on="status.readable"></em>
        <em v-else-if="item.id === 'ai' && status" class="settings-nav-dot" :data-on="status.ai_enabled"></em>
      </button>
    </nav>

    <p v-if="message" class="settings-toast" :class="{ error }">{{ message }}</p>

    <form v-if="tab === 'nas'" class="settings-form" @submit.prevent="saveNas">
      <div class="panel sheet">
        <div class="panel-head">
          <h2>NAS</h2>
          <span v-if="status" class="status-pill" :data-status="status.readable ? 'running' : 'failed'">{{ status.readable ? "已连接" : "未连接" }}</span>
        </div>
        <div class="sheet-body">
          <div v-if="status" class="route-flags">
            <em :data-on="status.readable">{{ status.readable ? "可读" : "不可读" }}</em>
            <em :data-on="status.writable">{{ status.writable ? "可写" : "不可写" }}</em>
            <em data-on="true">上次扫描 {{ scanWhen(status.last_scan_at) }}</em>
          </div>
          <p class="settings-kicker">连接</p>
          <label class="field">SMB 基本地址<span class="field-hint">只填 NAS 地址，例如 smb://192.168.31.88</span><input v-model="form.smb_host" placeholder="smb://192.168.31.88" /></label>
          <div class="field-pair">
            <label class="field">账户<input v-model="form.smb_username" placeholder="Samba 用户名" autocomplete="username" /></label>
            <label class="field">密码<input v-model="form.smb_password" type="password" autocomplete="current-password" :placeholder="status?.smb_password_set ? '已保存，留空则不修改' : 'SMB 密码'" /></label>
          </div>
          <div class="settings-actions">
            <button class="primary" type="submit" :disabled="saving">
              <span v-if="saving" class="btn-spinner" aria-hidden="true"></span>
              {{ saving ? "保存中…" : "保存" }}
            </button>
          </div>
        </div>
      </div>
    </form>

    <form v-else-if="tab === 'scan'" class="settings-form" @submit.prevent="saveScan">
      <div class="panel sheet">
        <div class="panel-head"><h2>扫描</h2></div>
        <div class="sheet-body">
          <div class="settings-scan">
            <label class="field">识别扩展名<span class="field-hint">一行一个</span><textarea v-model="form.extensions" rows="4" /></label>
            <label class="field">排除目录<span class="field-hint">一行一个，这些目录不进入索引</span><textarea v-model="form.excludes" rows="4" /></label>
            <label class="field">只索引这些路径<span class="field-hint">一行一个，留空表示整库</span><textarea v-model="form.includes" rows="3" /></label>
            <label class="field">收件箱<span class="field-hint">一行一个。这里面的书始终算未分类</span><textarea v-model="form.inbox" rows="3" /></label>
          </div>
          <div class="field-pair settings-numbers">
            <label class="field">解析并发<input v-model.number="form.concurrency" type="number" min="1" max="16" /></label>
            <label class="field">批量确认阈值<input v-model.number="form.batch_threshold" type="number" min="1" /></label>
          </div>
          <div class="settings-actions">
            <button class="primary" type="submit" :disabled="saving">
              <span v-if="saving" class="btn-spinner" aria-hidden="true"></span>
              {{ saving ? "保存中…" : "保存" }}
            </button>
          </div>
        </div>
      </div>
    </form>

    <form v-else-if="tab === 'ai'" class="settings-form" @submit.prevent="saveAi">
      <div class="panel sheet">
        <div class="panel-head">
          <h2>AI 模型</h2>
          <span class="status-pill" :data-status="status?.ai_enabled ? 'running' : 'failed'">{{ status?.ai_enabled ? "已配置" : "未配置" }}</span>
        </div>
        <div class="sheet-body">
          <p class="settings-kicker">兼容 OpenAI Chat Completions，可选预设或手动填写</p>
          <label class="field">
            服务商
            <span class="field-hint">选择后自动填充接口地址，并联动模型列表</span>
            <select v-model="aiProviderId" @change="onProviderChange">
              <option v-for="item in AI_PROVIDERS" :key="item.id" :value="item.id">{{ item.label }}</option>
            </select>
          </label>
          <label class="field">
            接口地址
            <span class="field-hint">{{ aiProviderId === "custom" ? "填写兼容 /v1 的完整地址" : "可用预设地址，也可改成手动地址" }}</span>
            <select v-if="aiProviderId !== 'custom' && providerUrlOptions.length" v-model="form.ai_base_url" @change="onBaseUrlChange">
              <option v-for="url in providerUrlOptions" :key="url" :value="url">{{ url }}</option>
              <option value="__custom_url__">手动输入地址…</option>
            </select>
            <input
              v-if="aiProviderId === 'custom' || form.ai_base_url === '__custom_url__' || !providerUrlOptions.includes(form.ai_base_url)"
              v-model="customBaseUrl"
              placeholder="https://api.example.com/v1"
              @input="onCustomBaseUrlInput"
            />
          </label>
          <div class="field-pair">
            <label class="field">
              模型
              <span class="field-hint">随服务商联动，也可手动输入</span>
              <select v-if="providerModels.length" v-model="modelSelect" @change="onModelSelectChange">
                <option v-for="item in providerModels" :key="item.id" :value="item.id">{{ item.label }}</option>
                <option value="__custom__">手动输入模型…</option>
              </select>
              <input
                v-if="!providerModels.length || modelSelect === '__custom__'"
                v-model="form.ai_model"
                :placeholder="aiProviderId === 'deepseek' ? 'deepseek-chat' : '模型名称'"
              />
            </label>
            <label class="field">
              API Key
              <span class="field-hint">完整粘贴，不要加 Bearer</span>
              <input v-model="form.ai_api_key" type="password" autocomplete="off" spellcheck="false" :placeholder="status?.ai_api_key_set ? '已保存，留空则不修改' : 'sk-…'" />
            </label>
          </div>
          <p v-if="aiMessage" class="notice" :class="{ error: aiError }">{{ aiMessage }}</p>
          <div class="settings-actions">
            <button class="ghost" type="button" :disabled="aiVerifying || saving" @click="verifyAi">{{ aiVerifying ? "验证中…" : "验证配置" }}</button>
            <button class="primary" type="submit" :disabled="saving || aiVerifying">
              <span v-if="saving" class="btn-spinner" aria-hidden="true"></span>
              {{ saving ? "保存中…" : "保存" }}
            </button>
          </div>
        </div>
      </div>
    </form>

    <form v-else class="settings-form" @submit.prevent="changePassword">
      <div class="panel sheet">
        <div class="panel-head"><h2>更换口令</h2></div>
        <div class="sheet-body">
          <div class="field-pair">
            <label class="field">原口令<input v-model="oldPassword" type="password" /></label>
            <label class="field">新口令<input v-model="password" type="password" /></label>
          </div>
          <div class="settings-actions">
            <button class="primary" type="submit" :disabled="saving">
              <span v-if="saving" class="btn-spinner" aria-hidden="true"></span>
              {{ saving ? "更新中…" : "更新口令" }}
            </button>
          </div>
        </div>
      </div>
    </form>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { api, ApiError } from "../api";
import { watchToastMessage } from "../toast";

type SettingsTab = "nas" | "scan" | "ai" | "password";

type AiProvider = {
  id: string;
  label: string;
  baseUrl: string;
  aliases?: string[];
  models: { id: string; label: string }[];
};

const AI_PROVIDERS: AiProvider[] = [
  {
    id: "deepseek",
    label: "DeepSeek",
    baseUrl: "https://api.deepseek.com",
    aliases: ["https://api.deepseek.com/v1"],
    models: [
      { id: "deepseek-chat", label: "deepseek-chat（通用）" },
      { id: "deepseek-reasoner", label: "deepseek-reasoner（推理）" },
      { id: "deepseek-flash", label: "deepseek-flash" },
    ],
  },
  {
    id: "openai",
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    models: [
      { id: "gpt-4o-mini", label: "gpt-4o-mini" },
      { id: "gpt-4o", label: "gpt-4o" },
      { id: "gpt-4.1-mini", label: "gpt-4.1-mini" },
      { id: "gpt-4.1", label: "gpt-4.1" },
    ],
  },
  {
    id: "moonshot",
    label: "月之暗面 Kimi",
    baseUrl: "https://api.moonshot.cn/v1",
    models: [
      { id: "moonshot-v1-8k", label: "moonshot-v1-8k" },
      { id: "moonshot-v1-32k", label: "moonshot-v1-32k" },
      { id: "moonshot-v1-128k", label: "moonshot-v1-128k" },
      { id: "kimi-k2-turbo-preview", label: "kimi-k2-turbo-preview" },
    ],
  },
  {
    id: "qwen",
    label: "通义千问",
    baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    models: [
      { id: "qwen-plus", label: "qwen-plus" },
      { id: "qwen-turbo", label: "qwen-turbo" },
      { id: "qwen-max", label: "qwen-max" },
    ],
  },
  {
    id: "zhipu",
    label: "智谱 GLM",
    baseUrl: "https://open.bigmodel.cn/api/paas/v4",
    models: [
      { id: "glm-4-flash", label: "glm-4-flash" },
      { id: "glm-4-air", label: "glm-4-air" },
      { id: "glm-4-plus", label: "glm-4-plus" },
    ],
  },
  {
    id: "custom",
    label: "手动配置",
    baseUrl: "",
    models: [],
  },
];

const tabs: { id: SettingsTab; label: string }[] = [
  { id: "nas", label: "NAS" },
  { id: "scan", label: "扫描" },
  { id: "ai", label: "AI 模型" },
  { id: "password", label: "口令" },
];

const tab = ref<SettingsTab>("nas");
const form = reactive({
  smb_host: "",
  smb_username: "",
  smb_password: "",
  extensions: "",
  excludes: "",
  includes: "",
  inbox: "",
  concurrency: 6,
  batch_threshold: 50,
  ai_base_url: "https://api.deepseek.com",
  ai_model: "deepseek-chat",
  ai_api_key: "",
});
const status = ref<any>(null);
const message = ref("");
const error = ref(false);
watchToastMessage(message, error);
const oldPassword = ref("");
const password = ref("");
const aiVerifying = ref(false);
const aiMessage = ref("");
const aiError = ref(false);
const saving = ref(false);
const aiProviderId = ref("deepseek");
const modelSelect = ref("deepseek-chat");
const customBaseUrl = ref("");

const currentProvider = computed(() => AI_PROVIDERS.find((item) => item.id === aiProviderId.value) || AI_PROVIDERS[AI_PROVIDERS.length - 1]);
const providerModels = computed(() => currentProvider.value.models);
const providerUrlOptions = computed(() => {
  const provider = currentProvider.value;
  if (!provider.baseUrl) return [] as string[];
  return [provider.baseUrl, ...(provider.aliases || [])];
});

function lines(value: string[]) {
  return (value || []).join("\n");
}

function scanWhen(value: string) {
  if (!value) return "还没有";
  return value.replace("T", " ").slice(0, 16);
}

function normalizeAiUrl(url: string) {
  return (url || "").trim().replace(/\/+$/, "").toLowerCase();
}

function matchProviderId(url: string) {
  const normalized = normalizeAiUrl(url);
  if (!normalized) return "custom";
  for (const provider of AI_PROVIDERS) {
    if (!provider.baseUrl) continue;
    const candidates = [provider.baseUrl, ...(provider.aliases || [])].map(normalizeAiUrl);
    if (candidates.includes(normalized)) return provider.id;
  }
  return "custom";
}

function syncModelSelect(model: string, providerId = aiProviderId.value) {
  const provider = AI_PROVIDERS.find((item) => item.id === providerId);
  const models = provider?.models || [];
  if (models.some((item) => item.id === model)) {
    modelSelect.value = model;
  } else {
    modelSelect.value = models.length ? "__custom__" : "__custom__";
  }
}

function syncAiSelectors(url: string, model: string) {
  const providerId = matchProviderId(url);
  const provider = AI_PROVIDERS.find((item) => item.id === providerId) || AI_PROVIDERS[AI_PROVIDERS.length - 1];
  aiProviderId.value = providerId;
  const urls = provider.baseUrl ? [provider.baseUrl, ...(provider.aliases || [])] : [];
  if (providerId === "custom") {
    form.ai_base_url = url;
    customBaseUrl.value = url;
  } else if (urls.includes(url)) {
    form.ai_base_url = url;
    customBaseUrl.value = "";
  } else {
    form.ai_base_url = "__custom_url__";
    customBaseUrl.value = url;
  }
  form.ai_model = model || provider.models[0]?.id || "";
  syncModelSelect(form.ai_model, providerId);
}

function onProviderChange() {
  const provider = currentProvider.value;
  if (provider.id === "custom") {
    if (form.ai_base_url === "__custom_url__") form.ai_base_url = customBaseUrl.value || "";
    customBaseUrl.value = form.ai_base_url;
    modelSelect.value = "__custom__";
    return;
  }
  form.ai_base_url = provider.baseUrl;
  customBaseUrl.value = "";
  const keep = provider.models.some((item) => item.id === form.ai_model);
  form.ai_model = keep ? form.ai_model : provider.models[0]?.id || "";
  syncModelSelect(form.ai_model, provider.id);
}

function onBaseUrlChange() {
  if (form.ai_base_url === "__custom_url__") {
    customBaseUrl.value = customBaseUrl.value || "";
    return;
  }
  customBaseUrl.value = "";
}

function onCustomBaseUrlInput() {
  form.ai_base_url = aiProviderId.value === "custom" ? customBaseUrl.value : "__custom_url__";
  if (aiProviderId.value !== "custom") {
    // keep provider, just use custom URL value at save time via resolvedAiBaseUrl
  }
}

function onModelSelectChange() {
  if (modelSelect.value === "__custom__") return;
  form.ai_model = modelSelect.value;
}

function resolvedAiBaseUrl() {
  if (aiProviderId.value === "custom") return customBaseUrl.value.trim();
  if (form.ai_base_url === "__custom_url__") return customBaseUrl.value.trim();
  return form.ai_base_url.trim();
}

function switchTab(next: SettingsTab) {
  tab.value = next;
  message.value = "";
  error.value = false;
  if (next !== "ai") {
    aiMessage.value = "";
    aiError.value = false;
  }
}

function applyStatus(data: any) {
  status.value = data;
  form.smb_host = data.smb_host ? `smb://${data.smb_host}` : form.smb_host;
  form.smb_username = data.smb_username || form.smb_username;
  form.extensions = lines(data.extensions);
  form.excludes = lines(data.excludes);
  form.includes = lines(data.includes);
  form.inbox = lines(data.inbox);
  form.concurrency = data.concurrency;
  form.batch_threshold = data.batch_threshold;
  const base = data.ai_base_url || "https://api.deepseek.com";
  const model = data.ai_model || "deepseek-chat";
  syncAiSelectors(base, model);
}

async function putSettings(body: Record<string, unknown>, okText: string) {
  if (saving.value) return;
  saving.value = true;
  error.value = false;
  try {
    const data = await api<any>("/api/settings", {
      method: "PUT",
      body: JSON.stringify(body),
    });
    applyStatus(data);
    message.value = okText;
    form.smb_password = "";
    form.ai_api_key = "";
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "保存失败";
    error.value = true;
  } finally {
    saving.value = false;
  }
}

async function load() {
  const data = await api<any>("/api/settings");
  applyStatus(data);
  form.smb_password = "";
  form.ai_api_key = "";
  form.smb_username = data.smb_username || "";
  form.smb_host = data.smb_host ? `smb://${data.smb_host}` : "";
}

async function saveNas() {
  await putSettings(
    {
      smb_host: form.smb_host.trim(),
      smb_username: form.smb_username.trim(),
      smb_password: form.smb_password,
    },
    "NAS 已保存",
  );
}

async function saveScan() {
  await putSettings(
    {
      extensions: form.extensions,
      excludes: form.excludes,
      includes: form.includes,
      inbox: form.inbox,
      concurrency: form.concurrency,
      batch_threshold: form.batch_threshold,
    },
    "扫描设置已保存",
  );
}

async function saveAi() {
  const base = resolvedAiBaseUrl();
  if (!base) {
    message.value = "请填写接口地址";
    error.value = true;
    return;
  }
  if (!form.ai_model.trim()) {
    message.value = "请填写模型名称";
    error.value = true;
    return;
  }
  await putSettings(
    {
      ai_base_url: base,
      ai_model: form.ai_model.trim(),
      ai_api_key: form.ai_api_key,
    },
    "AI 配置已保存",
  );
}

async function verifyAi() {
  aiVerifying.value = true;
  aiMessage.value = "";
  aiError.value = false;
  try {
    const base = resolvedAiBaseUrl();
    if (!base) throw new ApiError(400, "请填写接口地址");
    if (!form.ai_model.trim()) throw new ApiError(400, "请填写模型名称");
    const result = await api<{ ok: boolean; message: string; ai_model: string; reply?: string }>("/api/settings/ai-verify", {
      method: "POST",
      body: JSON.stringify({
        ai_base_url: base,
        ai_model: form.ai_model.trim(),
        ai_api_key: form.ai_api_key,
      }),
    });
    aiMessage.value = result.reply ? `${result.message}（${result.ai_model}：${result.reply}）` : `${result.message}（${result.ai_model}）`;
  } catch (err) {
    aiMessage.value = err instanceof ApiError ? err.message : "验证失败";
    aiError.value = true;
  } finally {
    aiVerifying.value = false;
  }
}

async function changePassword() {
  if (saving.value) return;
  saving.value = true;
  try {
    await api("/api/auth/password", {
      method: "POST",
      body: JSON.stringify({ old_password: oldPassword.value, password: password.value }),
    });
    message.value = "口令已更新";
    error.value = false;
    oldPassword.value = "";
    password.value = "";
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "更新失败";
    error.value = true;
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>
