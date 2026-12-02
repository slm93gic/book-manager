<template>
  <form class="login" @submit.prevent="submit">
    <p class="eyebrow">图书分类</p>
    <h1>{{ setup ? "设置口令" : "登录" }}</h1>
    <div class="field">
      <label>口令</label>
      <input v-model="password" type="password" autocomplete="current-password" />
    </div>
    <p v-if="error" class="notice error">{{ error }}</p>
    <button class="primary" type="submit">{{ setup ? "保存并进入" : "进入" }}</button>
  </form>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api, ApiError, saveToken } from "../api";
import { watchToastMessage } from "../toast";

const router = useRouter();
const setup = ref(false);
const password = ref("");
const error = ref("");
watchToastMessage(error, error);

onMounted(async () => {
  const status = await api<{ has_password: boolean; logged_in: boolean }>("/api/auth/status");
  setup.value = !status.has_password;
  if (status.logged_in) router.replace("/");
});

async function submit() {
  error.value = "";
  try {
    const path = setup.value ? "/api/auth/setup" : "/api/auth/login";
    const result = await api<{ token: string }>(path, {
      method: "POST",
      body: JSON.stringify({ password: password.value }),
    });
    saveToken(result.token);
    location.assign("/");
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : "登录失败";
  }
}
</script>
