const STORAGE_KEY = "internet_mouthpiece_state_v3";

const defaultState = {
  targetPreset: "老板",
  targetCustom: "",
  relationship: "",
  scenario: "职场",
  intent: "",
  intensity: 35,
  style: "polite",
  model: "auto",
  strategy: "direct",
  lastRequest: null,
  lastResponse: null,
};

const presets = [
  {
    title: "👔 职场：拒绝加班",
    fill: {
      targetPreset: "老板",
      relationship: "直属上级",
      scenario: "职场",
      style: "polite",
      intensity: 30,
      intent: "老板让我周末加班，我有事去不了。想礼貌拒绝，但要表现出我很敬业，只是这次真的不行。",
      model: "strong",
    },
  },
  {
    title: "🏠 家庭：催婚回怼",
    fill: {
      targetPreset: "父母",
      relationship: "亲戚",
      scenario: "家庭",
      style: "straight",
      intensity: 60,
      intent: "过年回家一直被催婚，烦死了。告诉他们我有自己的规划，不要咸吃萝卜淡操心，但是别吵架。",
      model: "general",
    },
  },
  {
    title: "📞 客服：退款不顺",
    fill: {
      targetPreset: "客服",
      relationship: "",
      scenario: "客服投诉",
      style: "straight",
      intensity: 75,
      intent: "买的东西质量有问题，客服一直推脱不给退款。我要投诉到底，要求马上退钱并赔偿。",
      model: "strong",
    },
  },
  {
    title: "🍵 社媒：反击杠精",
    fill: {
      targetPreset: "网友",
      relationship: "陌生人",
      scenario: "社媒评论",
      style: "green_tea",
      intensity: 50,
      intent: "这人明明不懂装懂还来教育我。我要用阴阳怪气的语气怼回去，显得他很无知，但我很优雅。",
      model: "general",
    },
  },
  {
    title: "🤯 网络：发疯文学",
    fill: {
      targetPreset: "网友",
      relationship: "",
      scenario: "网络对线",
      style: "freakout",
      intensity: 90,
      intent: "被气到了，不管了，我要发疯！胡言乱语！震慑对方！",
      model: "general",
    },
  },
  {
    title: "👪 家庭：拒绝催生",
    fill: {
      targetPreset: "父母",
      relationship: "长辈",
      scenario: "家庭",
      style: "polite",
      intensity: 40,
      intent: "别再催生了，我有自己的节奏。现在压力这么大，生了谁带？请尊重我的生活方式，不要用老观念绑架我。",
      model: "strong",
    },
  },
  {
    title: "💼 职场：拒绝背锅/加需求",
    fill: {
      targetPreset: "老板",
      relationship: "甲方/领导",
      scenario: "职场",
      style: "straight",
      intensity: 65,
      intent: "这个需求之前没说过，现在临时加会导致项目延期。而且这个问题不是我造成的，是上游数据的问题，我不背这个锅。请明确责任边界。",
      model: "strong",
    },
  },
];

function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...defaultState };
    const obj = JSON.parse(raw);
    return { ...defaultState, ...obj };
  } catch {
    return { ...defaultState };
  }
}

function saveState(state) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
}

function el(id) {
  return document.getElementById(id);
}

function getIntensityEmoji(val) {
  if (val < 20) return "🙏"; // 卑微/请求
  if (val < 40) return "🙂"; // 得体/微笑
  if (val < 60) return "😐"; // 严肃/无语
  if (val < 80) return "😠"; // 生气/不满
  return "🔥"; // 暴怒/开火
}

function updateIntensityUI(val) {
  el("intensityVal").textContent = val;
  el("intensityEmoji").textContent = getIntensityEmoji(val);
}

function setError(msg) {
  const box = el("error");
  box.textContent = msg || "";
}

function showToast(msg) {
  const t = el("toast");
  t.textContent = msg;
  t.classList.add("show");
  setTimeout(() => t.classList.remove("show"), 2000);
}

function setLoading(loading) {
  const btn = el("generate");
  const icon = btn.querySelector(".btn-icon");
  
  btn.disabled = loading;
  if (loading) {
    icon.textContent = "⏳";
    btn.childNodes[1].textContent = " 正在思考...";
  } else {
    icon.textContent = "✨";
    btn.childNodes[1].textContent = " 开始生成";
  }
}

function getTarget(state) {
  if (state.targetPreset === "_custom") return (state.targetCustom || "").trim();
  return (state.targetPreset || "").trim();
}

function validate(state) {
  const fields = [];
  if (!getTarget(state)) fields.push("对谁说");
  if (!(state.scenario || "").trim()) fields.push("场景");
  if (!(state.intent || "").trim()) fields.push("想说什么");
  if (fields.length) {
    setError(`请填写：${fields.join("、")}`);
    return false;
  }
  setError("");
  return true;
}

async function generateOnce(req) {
  const res = await fetch("/api/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
  });
  if (!res.ok) {
    let body = null;
    try {
      body = await res.json();
    } catch {
      body = null;
    }
    if (body && body.error && body.error.message) {
      throw new Error(body.error.message);
    }
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return await res.json();
}

function renderPresets(state) {
  const container = el("presets");
  container.innerHTML = "";
  presets.forEach((p) => {
    const btn = document.createElement("button");
    btn.className = "preset-chip";
    btn.textContent = p.title;
    btn.addEventListener("click", () => {
      Object.assign(state, p.fill);
      syncFormFromState(state);
      saveState(state);
      setError("");
      
      // Animation effect
      btn.style.transform = "scale(0.95)";
      setTimeout(() => btn.style.transform = "", 100);
    });
    container.appendChild(btn);
  });
}

function setStyleSelected(state) {
  document.querySelectorAll(".style-btn").forEach((b) => {
    const v = b.getAttribute("data-style");
    const on = v === state.style;
    if (on) b.classList.add("selected");
    else b.classList.remove("selected");
  });
}

function syncFormFromState(state) {
  el("targetPreset").value = state.targetPreset;
  
  const isCustom = state.targetPreset === "_custom";
  const customInput = el("targetCustom");
  if (isCustom) customInput.classList.remove("hidden");
  else customInput.classList.add("hidden");
  
  customInput.value = state.targetCustom;
  el("relationship").value = state.relationship;
  el("scenario").value = state.scenario;
  el("intent").value = state.intent;
  
  el("intensity").value = String(state.intensity);
  updateIntensityUI(state.intensity);
  
  const modelEl = el("model");
  if (modelEl) modelEl.value = state.model;
  const strategyEl = el("strategy");
  if (strategyEl) strategyEl.value = state.strategy || "direct";
  
  setStyleSelected(state);
  renderResult(state.lastResponse);
}

function readStateFromForm(state) {
  state.targetPreset = el("targetPreset").value;
  state.targetCustom = el("targetCustom").value;
  state.relationship = el("relationship").value;
  state.scenario = el("scenario").value;
  state.intent = el("intent").value;
  state.intensity = Number(el("intensity").value);
  const modelEl = el("model");
  state.model = modelEl ? modelEl.value : state.model;
  const strategyEl = el("strategy");
  state.strategy = strategyEl ? strategyEl.value : state.strategy;
}

function buildRequest(state) {
  return {
    target: getTarget(state),
    relationship: (state.relationship || "").trim(),
    scenario: (state.scenario || "").trim(),
    intent: (state.intent || "").trim(),
    intensity: state.intensity,
    style: state.style,
    model: state.model,
    generation_mode: state.strategy || "direct",
  };
}

function renderResult(resp) {
  const container = el("resultContainer");
  const textBox = el("resultText");
  const emptyState = container.querySelector(".empty-state");
  const retryBtn = el("retry");
  const providerEl = el("provider");

  if (!resp) {
    emptyState.classList.remove("hidden");
    textBox.classList.add("hidden");
    retryBtn.classList.add("hidden");
    if (providerEl) providerEl.textContent = "";
    return;
  }
  
  emptyState.classList.add("hidden");
  textBox.classList.remove("hidden");
  textBox.textContent = resp.text || "";
  retryBtn.classList.remove("hidden");
  
  if (providerEl) {
    const p = (resp.meta && resp.meta.provider) || "";
    const map = {
      ark: "豆包 Ark",
      local: "本地规则引擎",
      local_fallback: "本地兜底（Ark不可用时）",
    };
    providerEl.textContent = map[p] ? `生成引擎：${map[p]}` : "";
  }
}

async function copyToClipboard(text) {
  if (!text) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    }
    showToast("已复制到剪贴板");
  } catch (e) {
    setError("复制失败");
  }
}

function boot() {
  const state = loadState();

  renderPresets(state);
  syncFormFromState(state);

  // Event Listeners
  el("reset").addEventListener("click", () => {
    if(confirm("确定要清空所有内容吗？")) {
      Object.assign(state, { ...defaultState });
      syncFormFromState(state);
      saveState(state);
      setError("");
    }
  });

  el("targetPreset").addEventListener("change", () => {
    state.targetPreset = el("targetPreset").value;
    syncFormFromState(state); // Update visibility of custom input
    saveState(state);
  });
  
  el("targetCustom").addEventListener("input", () => {
    state.targetCustom = el("targetCustom").value;
    saveState(state);
  });
  
  el("relationship").addEventListener("input", () => {
    state.relationship = el("relationship").value;
    saveState(state);
  });
  
  el("scenario").addEventListener("change", () => {
    state.scenario = el("scenario").value;
    saveState(state);
  });
  
  el("intent").addEventListener("input", () => {
    state.intent = el("intent").value;
    saveState(state);
  });
  
  el("intensity").addEventListener("input", () => {
    state.intensity = Number(el("intensity").value);
    updateIntensityUI(state.intensity);
    saveState(state);
  });
  
  el("model").addEventListener("change", () => {
    state.model = el("model").value;
    saveState(state);
  });
  
  const strategyEl = el("strategy");
  if (strategyEl) {
    strategyEl.addEventListener("change", () => {
      state.strategy = strategyEl.value;
      saveState(state);
    });
  }

  document.querySelectorAll(".style-btn").forEach((b) => {
    b.addEventListener("click", () => {
      state.style = b.getAttribute("data-style") || "polite";
      setStyleSelected(state);
      saveState(state);
    });
  });
  
  // Advanced Toggle (Removed from UI)
  // el("advancedToggle").addEventListener("click", () => {
  //   const opts = el("advancedOptions");
  //   const arrow = el("advancedToggle").querySelector(".arrow");
  //   opts.classList.toggle("hidden");
  //   arrow.textContent = opts.classList.contains("hidden") ? "▼" : "▲";
  // });

  // Copy
  el("copyText").addEventListener("click", () => {
    const text = el("resultText").textContent;
    if (text) copyToClipboard(text);
  });

  async function doGenerate(useLast) {
    readStateFromForm(state);
    if (!validate(state)) return;

    const req = useLast && state.lastRequest ? state.lastRequest : buildRequest(state);
    state.lastRequest = req;
    saveState(state);

    setLoading(true);
    setError("");
    try {
      const reply = await generateOnce(req);
      state.lastResponse = reply;
      saveState(state);
      renderResult(reply);
      setLoading(false);
    } catch (err) {
      setLoading(false);
      setError(`出错了：${String(err && err.message ? err.message : err)}`);
    }
  }

  el("generate").addEventListener("click", () => doGenerate(false));
  el("retry").addEventListener("click", () => doGenerate(true));
}

window.addEventListener("DOMContentLoaded", boot);
