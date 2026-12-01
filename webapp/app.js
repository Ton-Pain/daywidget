const tg = window.Telegram ? window.Telegram.WebApp : null;
if (tg) {
  tg.ready();
  tg.expand();
  try { tg.setHeaderColor("#07090e"); tg.setBackgroundColor("#07090e"); } catch (_) {}
}

const ACCENTS = ["#4DA3FF", "#34D399", "#A78BFA", "#F472B6", "#FB923C", "#FACC15"];
const DAYS = [
  { key: "mon", label: "Пн" },
  { key: "tue", label: "Вт" },
  { key: "wed", label: "Ср" },
  { key: "thu", label: "Чт" },
  { key: "fri", label: "Пт" },
  { key: "sat", label: "Сб" },
];

let state = {
  user: null,
  week: { mon: [], tue: [], wed: [], thu: [], fri: [], sat: [] },
  overrides: [],
  presets: {},
  bell_presets: {},
  preview: null,
  bot_username: "",
  public_url: window.location.origin,
  activeDay: "mon",
  previewSize: "medium",
  editingIndex: null,
};

const $ = (id) => document.getElementById(id);

function haptic(type = "light") {
  try { tg?.HapticFeedback?.impactOccurred(type); } catch (_) {}
}

let toastTimer = null;
function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2300);
}

async function api(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    "X-Telegram-Init-Data": tg?.initData || "",
    ...(options.headers || {}),
  };
  const resp = await fetch(path, { ...options, headers });
  if (!resp.ok) {
    let errText = "Ошибка запроса";
    try { const j = await resp.json(); errText = j.detail || errText; } catch (_) {}
    throw new Error(errText);
  }
  return resp.json();
}

function hexToRgba(hex, alpha) {
  const h = (hex || "#11151E").replace("#", "");
  const r = parseInt(h.slice(0, 2), 16) || 17;
  const g = parseInt(h.slice(2, 4), 16) || 21;
  const b = parseInt(h.slice(4, 6), 16) || 30;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function resolvePublicUrl(serverUrl) {
  const origin = window.location.origin || "";
  const raw = (serverUrl || "").replace(/\/+$/, "");
  if (raw.startsWith("https://")) return raw;
  if (origin.startsWith("https://")) return origin.replace(/\/+$/, "");
  return raw || origin;
}

// =========================================================================
// Live Widget Preview Renderer
// =========================================================================
function renderWidgetPreview() {
  const card = $("widgetPreview");
  const data = state.preview;
  if (!data || !state.user) return;

  const theme = state.user.theme;
  const pal = state.presets[theme.preset] || data.theme.palette;
  const op = theme.opacity ?? 0.72;
  const accent = theme.accent || "#4DA3FF";

  document.documentElement.style.setProperty("--accent", accent);
  card.style.background = `linear-gradient(155deg, ${hexToRgba(pal.bg, op)}, ${hexToRgba(pal.card, Math.min(1, op + 0.08))})`;
  card.style.color = pal.text;
  card.style.borderColor = pal.border;

  const badgeText = (theme.show_countdown && data.countdown?.text)
    ? data.countdown.text
    : (data.status?.headline || "DayGlass");

  const maxRows = state.previewSize === "large" ? 7 : 4;
  const lessons = data.lessons || [];
  let visible = lessons.filter((l) => !l.is_past);
  if (!visible.length) visible = lessons;
  visible = visible.slice(0, maxRows);

  const noteHtml = data.meta?.note
    ? `<div class="widget-note">Замена: ${escapeHtml(data.meta.note)}</div>`
    : "";

  let rowsHtml = "";
  if (!visible.length) {
    rowsHtml = `<div class="w-empty">Кинь скриншот расписания в чат бота — уроки появятся здесь</div>`;
  } else {
    rowsHtml = visible.map((l) => {
      const curStyle = l.is_current
        ? `style="background:${hexToRgba(accent, 0.18)}; border-color:${hexToRgba(accent, 0.35)}"`
        : "";
      const numStyle = l.is_current ? `style="color:${accent}; opacity:1"` : "";
      const roomHtml = theme.show_rooms && l.room
        ? `<span class="w-room" style="color:${l.is_current ? accent : pal.muted}">${escapeHtml(l.room)}</span>`
        : "";
      const timeHtml = theme.show_times && l.start
        ? `<span class="w-time" style="color:${pal.muted}">${escapeHtml(l.start)}</span>`
        : "";
      return `
        <div class="w-row ${l.is_current ? "current" : ""}" ${curStyle}>
          <span class="w-num" ${numStyle}>${l.num}</span>
          <span class="w-name">${escapeHtml(l.name)}</span>
          ${roomHtml}
          ${timeHtml}
        </div>
      `;
    }).join("");
  }

  card.innerHTML = `
    <div class="widget-head">
      <div class="widget-day">${escapeHtml(data.meta?.day_label || "Расписание")}</div>
      <div class="widget-badge" style="background:${hexToRgba(accent, 0.18)}; color:${accent}">${escapeHtml(badgeText)}</div>
    </div>
    ${noteHtml}
    <div class="widget-rows">${rowsHtml}</div>
  `;
}

// =========================================================================
// Themes & Settings UI
// =========================================================================
function renderThemeControls() {
  const theme = state.user.theme;
  const grid = $("themeGrid");
  grid.innerHTML = Object.entries(state.presets).map(([key, pal]) => `
    <button class="theme-chip ${theme.preset === key ? "active" : ""}" data-preset="${key}">
      <div class="theme-swatch" style="background:linear-gradient(135deg, ${pal.bg}, ${pal.card})"></div>
      <span>${escapeHtml(pal.name)}</span>
    </button>
  `).join("");

  grid.querySelectorAll(".theme-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic("light");
      state.user.theme.preset = btn.dataset.preset;
      renderThemeControls();
      renderWidgetPreview();
      debouncedSaveSettings();
    });
  });

  const acc = $("accentPicker");
  acc.innerHTML = ACCENTS.map((c) => `
    <button class="color-dot ${theme.accent.toUpperCase() === c ? "active" : ""}"
      style="background:${c}" data-color="${c}"></button>
  `).join("");
  acc.querySelectorAll(".color-dot").forEach((dot) => {
    dot.addEventListener("click", () => {
      haptic("light");
      state.user.theme.accent = dot.dataset.color;
      renderThemeControls();
      renderWidgetPreview();
      debouncedSaveSettings();
    });
  });

  const pct = Math.round((theme.opacity ?? 0.72) * 100);
  $("opacitySlider").value = pct;
  $("opacityVal").textContent = `${pct}%`;
  $("optRooms").checked = theme.show_rooms !== false;
  $("optTimes").checked = theme.show_times !== false;
  $("optTeacher").checked = Boolean(theme.show_teacher);
  $("optCountdown").checked = theme.show_countdown !== false;
  $("switchHourSelect").value = String(state.user.switch_hour ?? 16);
  $("tzSelect").value = String(state.user.tz_offset ?? 3);
  $("paritySelect").value = state.user.parity_mode || "none";
}

let settingsTimer = null;
function debouncedSaveSettings() {
  clearTimeout(settingsTimer);
  settingsTimer = setTimeout(saveSettingsNow, 380);
}

async function saveSettingsNow() {
  try {
    const res = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({
        theme: state.user.theme,
        tz_offset: Number($("tzSelect").value),
        switch_hour: Number($("switchHourSelect").value),
        parity_mode: $("paritySelect").value,
      }),
    });
    state.user = res.user;
    state.preview = res.preview;
    renderWidgetPreview();
    showToast("Настройки сохранены");
  } catch (e) {
    showToast(e.message);
  }
}

// =========================================================================
// Schedule Editor
// =========================================================================
function renderDayTabs() {
  const wrap = $("dayTabs");
  wrap.innerHTML = DAYS.map((d) => {
    const count = (state.week[d.key] || []).length;
    return `
      <button class="day-tab ${state.activeDay === d.key ? "active" : ""}" data-day="${d.key}">
        ${d.label}${count ? '<span class="dot"></span>' : ""}
      </button>
    `;
  }).join("");

  wrap.querySelectorAll(".day-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic("light");
      state.activeDay = btn.dataset.day;
      renderDayTabs();
      renderLessonList();
    });
  });
}

function renderLessonList() {
  const list = $("lessonList");
  const lessons = state.week[state.activeDay] || [];
  $("syncedBanner").classList.toggle("hidden", !state.user?.synced_owner_id);

  if (!lessons.length) {
    list.innerHTML = `<div class="glass-panel"><div class="w-empty">В этот день уроков нет</div></div>`;
    return;
  }

  list.innerHTML = lessons.map((l, idx) => {
    const metaParts = [];
    if (l.start) metaParts.push(l.end ? `${l.start}–${l.end}` : l.start);
    if (l.room) metaParts.push(`каб. ${l.room}`);
    if (l.week === "upper") metaParts.push("Числитель");
    if (l.week === "lower") metaParts.push("Знаменатель");
    return `
      <div class="lesson-item" data-idx="${idx}">
        <div class="lesson-idx">${l.num}</div>
        <div class="lesson-main">
          <div class="lesson-title">${escapeHtml(l.name)}</div>
          <div class="lesson-meta">${escapeHtml(metaParts.join(" · ") || "Нажми, чтобы указать время или кабинет")}</div>
        </div>
        <div class="lesson-arrows">
          <button class="mini-move" data-move="-1" data-idx="${idx}">▲</button>
          <button class="mini-move" data-move="1" data-idx="${idx}">▼</button>
        </div>
      </div>
    `;
  }).join("");

  list.querySelectorAll(".lesson-item").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (e.target.closest(".mini-move")) return;
      openLessonSheet(Number(el.dataset.idx));
    });
  });

  list.querySelectorAll(".mini-move").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const idx = Number(btn.dataset.idx);
      const dir = Number(btn.dataset.move);
      moveLesson(idx, dir);
    });
  });
}

async function persistWeek() {
  try {
    const res = await api("/api/schedule", {
      method: "PUT",
      body: JSON.stringify({ week: state.week }),
    });
    state.preview = res.preview;
    if (state.user) state.user.synced_owner_id = null;
    renderDayTabs();
    renderLessonList();
    renderWidgetPreview();
    renderConnectTab();
    showToast("Расписание обновлено");
  } catch (e) {
    showToast(e.message);
  }
}

function moveLesson(idx, dir) {
  const arr = state.week[state.activeDay];
  const target = idx + dir;
  if (target < 0 || target >= arr.length) return;
  haptic("light");
  [arr[idx], arr[target]] = [arr[target], arr[idx]];
  arr.forEach((l, i) => { l.num = i + 1; });
  persistWeek();
}

function openLessonSheet(idx = null) {
  state.editingIndex = idx;
  const arr = state.week[state.activeDay] || [];
  const bells = state.user?.bells || [];

  if (idx === null) {
    const nextNum = arr.length + 1;
    const defBell = bells[nextNum - 1] || ["", ""];
    $("sheetTitle").textContent = `Новый урок №${nextNum}`;
    $("editName").value = "";
    $("editStart").value = defBell[0] || "";
    $("editEnd").value = defBell[1] || "";
    $("editRoom").value = "";
    $("editTeacher").value = "";
    $("editWeek").value = "all";
    $("deleteLessonBtn").classList.add("hidden");
  } else {
    const l = arr[idx];
    $("sheetTitle").textContent = `Урок №${l.num}`;
    $("editName").value = l.name || "";
    $("editStart").value = l.start || "";
    $("editEnd").value = l.end || "";
    $("editRoom").value = l.room || "";
    $("editTeacher").value = l.teacher || "";
    $("editWeek").value = l.week || "all";
    $("deleteLessonBtn").classList.remove("hidden");
  }

  $("lessonSheet").classList.remove("hidden");
}

function closeLessonSheet() {
  $("lessonSheet").classList.add("hidden");
}

// =========================================================================
// Overrides, Countdown & Connect Tab
// =========================================================================
function renderPulseTab() {
  const cd = state.user?.countdown || {};
  $("cdLabel").value = cd.label || "";
  $("cdDate").value = cd.date || "";

  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  if (!$("ovDate").value) $("ovDate").value = tomorrow;

  const wrap = $("overridesList");
  if (!state.overrides.length) {
    wrap.innerHTML = "";
    return;
  }
  wrap.innerHTML = state.overrides.map((o) => `
    <div class="ov-item">
      <div><strong>${escapeHtml(o.date)}</strong> · ${escapeHtml(o.note || "Изменены уроки")}</div>
      <button class="mini-copy" data-del-ov="${escapeHtml(o.date)}">Удалить</button>
    </div>
  `).join("");

  wrap.querySelectorAll("[data-del-ov]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        const res = await api(`/api/override/${btn.dataset.delOv}`, { method: "DELETE" });
        state.overrides = state.overrides.filter((x) => x.date !== btn.dataset.delOv);
        state.preview = res.preview;
        renderPulseTab();
        renderWidgetPreview();
        showToast("Замена удалена");
      } catch (e) { showToast(e.message); }
    });
  });
}

function renderConnectTab() {
  const token = state.user?.widget_token || "";
  const jsonUrl = `${state.public_url}/w/${token}/json`;
  $("androidJsonUrl").textContent = jsonUrl;
  $("iosJsonUrl").textContent = jsonUrl;
  $("myShareCode").textContent = state.user?.share_code || "------";
  $("followersCount").textContent = `Подключено одноклассников: ${state.followers || 0}`;

  const isSynced = Boolean(state.user?.synced_owner_id);
  $("syncPill").classList.toggle("hidden", !isSynced);
  $("detachSyncBtn").classList.toggle("hidden", !isSynced);
}

// =========================================================================
// Event Wiring
// =========================================================================
function wireEvents() {
  // Bottom Dock Navigation
  document.querySelectorAll(".dock-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic("light");
      document.querySelectorAll(".dock-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      $(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });

  // Preview size switch
  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic("light");
      document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.previewSize = btn.dataset.size;
      renderWidgetPreview();
    });
  });

  // Studio controls
  $("opacitySlider").addEventListener("input", (e) => {
    const val = Number(e.target.value);
    $("opacityVal").textContent = `${val}%`;
    state.user.theme.opacity = val / 100;
    renderWidgetPreview();
    debouncedSaveSettings();
  });

  [
    ["optRooms", "show_rooms"],
    ["optTimes", "show_times"],
    ["optTeacher", "show_teacher"],
    ["optCountdown", "show_countdown"],
  ].forEach(([id, key]) => {
    $(id).addEventListener("change", (e) => {
      haptic("light");
      state.user.theme[key] = e.target.checked;
      renderWidgetPreview();
      debouncedSaveSettings();
    });
  });

  $("switchHourSelect").addEventListener("change", saveSettingsNow);
  $("tzSelect").addEventListener("change", saveSettingsNow);
  $("paritySelect").addEventListener("change", saveSettingsNow);

  // Schedule sheet
  $("addLessonBtn").addEventListener("click", () => openLessonSheet(null));
  $("closeSheetBtn").addEventListener("click", closeLessonSheet);
  $("lessonSheet").addEventListener("click", (e) => { if (e.target === $("lessonSheet")) closeLessonSheet(); });

  $("saveLessonBtn").addEventListener("click", () => {
    const name = $("editName").value.trim();
    if (!name) return showToast("Введи название предмета");
    const arr = state.week[state.activeDay] || [];
    const item = {
      num: state.editingIndex === null ? arr.length + 1 : arr[state.editingIndex].num,
      name,
      start: $("editStart").value,
      end: $("editEnd").value,
      room: $("editRoom").value.trim(),
      teacher: $("editTeacher").value.trim(),
      week: $("editWeek").value,
    };
    if (state.editingIndex === null) arr.push(item);
    else arr[state.editingIndex] = item;
    arr.forEach((l, i) => { l.num = i + 1; });
    state.week[state.activeDay] = arr;
    closeLessonSheet();
    persistWeek();
  });

  $("deleteLessonBtn").addEventListener("click", () => {
    if (state.editingIndex === null) return;
    const arr = state.week[state.activeDay] || [];
    arr.splice(state.editingIndex, 1);
    arr.forEach((l, i) => { l.num = i + 1; });
    closeLessonSheet();
    persistWeek();
  });

  $("importHintBtn").addEventListener("click", () => {
    showToast("Просто отправь скриншот в чат с ботом");
    setTimeout(() => tg?.close(), 800);
  });

  // Bell presets sheet
  $("openBellsBtn").addEventListener("click", () => $("bellsSheet").classList.remove("hidden"));
  $("closeBellsBtn").addEventListener("click", () => $("bellsSheet").classList.add("hidden"));
  $("bellsSheet").addEventListener("click", (e) => { if (e.target === $("bellsSheet")) $("bellsSheet").classList.add("hidden"); });

  document.querySelectorAll("[data-bells]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const preset = state.bell_presets[btn.dataset.bells];
      if (!preset) return;
      DAYS.forEach(({ key }) => {
        (state.week[key] || []).forEach((l, idx) => {
          if (preset[idx]) {
            l.start = preset[idx][0];
            l.end = preset[idx][1];
          }
        });
      });
      $("bellsSheet").classList.add("hidden");
      await api("/api/settings", { method: "PUT", body: JSON.stringify({ bells: preset }) });
      await persistWeek();
    });
  });

  // Countdown
  $("saveCountdownBtn").addEventListener("click", async () => {
    const label = $("cdLabel").value.trim();
    const dt = $("cdDate").value;
    if (!label || !dt) return showToast("Укажи название и дату");
    try {
      const res = await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ countdown: { label, date: dt } }),
      });
      state.user = res.user;
      state.preview = res.preview;
      renderWidgetPreview();
      showToast("Таймер добавлен на виджет");
    } catch (e) { showToast(e.message); }
  });

  $("clearCountdownBtn").addEventListener("click", async () => {
    $("cdLabel").value = "";
    $("cdDate").value = "";
    const res = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ countdown: {} }),
    });
    state.user = res.user;
    state.preview = res.preview;
    renderWidgetPreview();
    showToast("Таймер убран");
  });

  // Manual override
  $("saveOverrideBtn").addEventListener("click", async () => {
    const target_date = $("ovDate").value;
    const note = $("ovNote").value.trim();
    if (!target_date || !note) return showToast("Выбери дату и напиши заметку");
    try {
      const res = await api("/api/override", {
        method: "POST",
        body: JSON.stringify({ target_date, note }),
      });
      state.preview = res.preview;
      const existing = state.overrides.find((o) => o.date === target_date);
      if (existing) existing.note = note;
      else state.overrides.push({ date: target_date, note });
      $("ovNote").value = "";
      renderPulseTab();
      renderWidgetPreview();
      showToast("Плашка замены сохранена");
    } catch (e) { showToast(e.message); }
  });

  // OS switcher
  document.querySelectorAll(".seg-wide-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".seg-wide-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".os-pane").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`os-${btn.dataset.os}`).classList.add("active");
    });
  });

  // Android 1-tap bind via HTTPS bridge (bypasses Telegram WebView custom-scheme block)
  $("bindAndroidBtn").addEventListener("click", () => {
    const token = state.user?.widget_token;
    if (!token) return showToast("Сначала открой студию из Telegram");
    const bridgeUrl = `${state.public_url}/bind?token=${encodeURIComponent(token)}`;
    if (tg?.openLink) {
      tg.openLink(bridgeUrl);
    } else {
      window.location.href = bridgeUrl;
    }
    showToast("Открываем DayGlass в браузере...");
  });

  // iOS Scriptable 1-tap copy
  $("copyIosScriptBtn").addEventListener("click", async () => {
    const url = `${state.public_url}/w/${state.user.widget_token}/scriptable.js`;
    try {
      const resp = await fetch(url);
      const code = await resp.text();
      await navigator.clipboard.writeText(code);
      showToast("Скрипт скопирован — вставь в Scriptable");
    } catch (_) {
      window.open(url, "_blank");
    }
  });

  // Copy buttons
  document.querySelectorAll(".mini-copy[data-copy]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const txt = $(btn.dataset.copy).textContent;
      try {
        await navigator.clipboard.writeText(txt);
        showToast("Ссылка скопирована");
      } catch (_) { showToast("Не удалось скопировать"); }
    });
  });

  // Share class link
  $("shareLinkBtn").addEventListener("click", async () => {
    const code = state.user.share_code;
    const link = state.bot_username
      ? `https://t.me/${state.bot_username}?start=join_${code}`
      : code;
    const shareText = `Подключи наше расписание на виджет телефона: ${link}`;
    if (tg?.openTelegramLink && state.bot_username) {
      tg.openTelegramLink(`https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent("Живой виджет нашего расписания:")}`);
    } else {
      await navigator.clipboard.writeText(shareText);
      showToast("Ссылка класса скопирована");
    }
  });

  // Join class
  $("joinClassBtn").addEventListener("click", async () => {
    const code = $("joinCodeInput").value.trim().toUpperCase();
    if (code.length < 4) return showToast("Введи 6-значный код");
    try {
      const res = await api("/api/class/join", {
        method: "POST",
        body: JSON.stringify({ share_code: code, live_sync: true }),
      });
      state.user = res.user;
      state.week = res.week;
      state.preview = res.preview;
      $("joinCodeInput").value = "";
      renderDayTabs();
      renderLessonList();
      renderWidgetPreview();
      renderConnectTab();
      showToast(`Подключено расписание (${res.owner_name})`);
    } catch (e) { showToast(e.message); }
  });

  $("detachSyncBtn").addEventListener("click", async () => {
    const res = await api("/api/class/detach", { method: "POST" });
    state.user = res.user;
    renderConnectTab();
    renderLessonList();
    showToast("Синхронизация отключена");
  });

  $("rotateTokenBtn").addEventListener("click", async () => {
    if (!confirm("Сбросить ключ? Старые виджеты перестанут обновляться до повторной привязки.")) return;
    const res = await api("/api/token/rotate", { method: "POST" });
    state.user.widget_token = res.widget_token;
    renderConnectTab();
    showToast("Секретный ключ обновлён");
  });
}

// =========================================================================
// Boot
// =========================================================================
async function init() {
  wireEvents();
  try {
    const data = await api("/api/me");
    state.user = data.user;
    state.week = data.week;
    state.overrides = data.overrides || [];
    state.followers = data.followers || 0;
    state.presets = data.presets || {};
    state.bell_presets = data.bell_presets || {};
    state.preview = data.preview;
    state.bot_username = data.bot_username || "";
    state.public_url = resolvePublicUrl(data.public_url);

    renderThemeControls();
    renderWidgetPreview();
    renderDayTabs();
    renderLessonList();
    renderPulseTab();
    renderConnectTab();
  } catch (e) {
    showToast("Открой студию внутри Telegram-бота");
    console.error(e);
  }
}

init();
