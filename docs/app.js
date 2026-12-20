const MASTERED_KEY = "news_vocab_mastered_ids_v1";

const state = {
  items: [],
  episodes: [],
  filter: "active",
  query: "",
  mastered: new Set(),
  playbackRate: 1.0,
};

function loadMastered() {
  try {
    const raw = localStorage.getItem(MASTERED_KEY);
    if (raw) state.mastered = new Set(JSON.parse(raw));
  } catch (_) {}
}

function saveMastered() {
  try {
    localStorage.setItem(MASTERED_KEY, JSON.stringify([...state.mastered]));
  } catch (_) {}
}

function isMastered(item) {
  return Boolean(item.mastered) || state.mastered.has(item.id);
}

function playAudio(src, label) {
  const wrap = document.getElementById("player-wrap");
  const player = document.getElementById("audio-player");
  const nowPlaying = document.getElementById("now-playing");

  wrap.classList.remove("hidden");
  nowPlaying.textContent = label;
  player.src = src;
  player.playbackRate = state.playbackRate;
  player.play().catch(() => {});
}

function tagBadgeHtml(tag) {
  if (tag === "phrase") return '<span class="tag tag-phrase">表現</span>';
  return "";
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderEpisodes() {
  const container = document.getElementById("episodes-list");
  if (!state.episodes.length) {
    container.innerHTML = '<div class="empty-msg">まだエピソードが取得されていません。</div>';
    return;
  }

  // Show latest entry per show
  const seen = new Set();
  const latest = [];
  for (const ep of state.episodes) {
    if (!seen.has(ep.show_id)) {
      seen.add(ep.show_id);
      latest.push(ep);
    }
  }

  container.innerHTML = latest
    .map((ep) => {
      const playBtn = ep.audio_url
        ? `<button class="btn-ghost ep-play-btn" data-url="${escapeHtml(ep.audio_url)}" data-label="${escapeHtml(ep.short_name + ": " + ep.title)}" type="button">再生</button>`
        : "";
      const linkBtn = ep.episode_url
        ? `<a class="btn-ghost" href="${escapeHtml(ep.episode_url)}" target="_blank" rel="noopener noreferrer">元URL</a>`
        : "";
      const srcBadge =
        ep.transcript_source === "youtube_captions"
          ? "字幕"
          : ep.transcript_source === "npr_page"
          ? "公式"
          : ep.transcript_source === "manual_file"
          ? "手動"
          : "概要";

      return `
        <div class="ep-row">
          <div class="ep-info">
            <div class="ep-show">${escapeHtml(ep.short_name)} · ${escapeHtml(ep.published)} · ${srcBadge}</div>
            <div class="ep-title">${escapeHtml(ep.title)}</div>
          </div>
          <div class="ep-actions">
            ${playBtn}
            ${linkBtn}
          </div>
        </div>`;
    })
    .join("");

  container.querySelectorAll(".ep-play-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      playAudio(btn.dataset.url, btn.dataset.label);
    });
  });
}

function getFilteredItems() {
  const q = state.query.trim().toLowerCase();
  return state.items.filter((it) => {
    if (state.filter === "active" && isMastered(it)) return false;
    if (state.filter === "phrase" && it.tag !== "phrase") return false;
    if (state.filter === "abc" && it.show_id !== "abc") return false;
    if (state.filter === "npr" && it.show_id !== "npr") return false;

    if (q) {
      const hay = `${it.term} ${it.meaning_ja} ${it.example} ${it.note_ja}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function renderList() {
  const list = document.getElementById("vocab-list");
  const count = document.getElementById("item-count");
  const items = getFilteredItems();
  count.textContent = String(items.length);

  if (!items.length) {
    list.innerHTML = '<li class="empty-msg">該当する表現がありません。</li>';
    return;
  }

  list.innerHTML = items
    .map((it) => {
      const done = isMastered(it);
      const showLabel = it.show_id === "abc" ? "ABC" : "Up First";
      const noteHtml = it.note_ja ? `<div class="vocab-note">メモ: ${escapeHtml(it.note_ja)}</div>` : "";
      return `
        <li class="vocab-item ${done ? "mastered" : ""}" data-id="${escapeHtml(it.id)}">
          <div class="vocab-top">
            <div class="vocab-main">
              <div class="vocab-term-row">
                <span class="vocab-term">${escapeHtml(it.term)}</span>
                ${tagBadgeHtml(it.tag)}
              </div>
              <div class="vocab-meaning">${escapeHtml(it.meaning_ja)}</div>
              <div class="vocab-submeta">${escapeHtml(it.date)} · ${showLabel}</div>
            </div>
            <button class="done-btn ${done ? "is-done" : ""}" data-id="${escapeHtml(it.id)}" type="button">
              ${done ? "済" : "覚えた"}
            </button>
          </div>
          <div class="vocab-example hidden">
            ${escapeHtml(it.example)}
            ${noteHtml}
          </div>
        </li>`;
    })
    .join("");

  list.querySelectorAll(".vocab-main").forEach((el) => {
    el.addEventListener("click", () => {
      const ex = el.closest(".vocab-item").querySelector(".vocab-example");
      ex.classList.toggle("hidden");
    });
  });

  list.querySelectorAll(".done-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const id = btn.dataset.id;
      if (state.mastered.has(id)) state.mastered.delete(id);
      else state.mastered.add(id);
      saveMastered();
      renderList();
    });
  });
}

function exportCsv() {
  const rows = [["date", "show", "tag", "term", "meaning_ja", "example", "note_ja", "mastered"]];
  for (const it of state.items) {
    rows.push([
      it.date,
      it.show_id,
      it.tag,
      it.term,
      it.meaning_ja,
      it.example,
      it.note_ja || "",
      isMastered(it) ? "1" : "0",
    ]);
  }
  const csv = rows
    .map((r) => r.map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(","))
    .join("\n");
  const blob = new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "news-vocab.csv";
  a.click();
  URL.revokeObjectURL(url);
}

async function init() {
  loadMastered();

  document.getElementById("play-preview-btn").addEventListener("click", () => {
    playAudio("./audio/latest_preview.mp3", "聞く前予習ブリーフィング");
  });

  document.getElementById("play-review-btn").addEventListener("click", () => {
    playAudio("./audio/latest_review.mp3", "耳だけ復習モード");
  });

  document.querySelectorAll(".speed-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.playbackRate = Number(btn.dataset.rate) || 1.0;
      const player = document.getElementById("audio-player");
      player.playbackRate = state.playbackRate;
      document.querySelectorAll(".speed-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
    });
  });

  document.querySelectorAll(".filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.filter = btn.dataset.filter;
      document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderList();
    });
  });

  document.getElementById("search-input").addEventListener("input", (e) => {
    state.query = e.target.value;
    renderList();
  });

  document.getElementById("export-csv-btn").addEventListener("click", exportCsv);

  document.getElementById("copy-rss-btn").addEventListener("click", async () => {
    const rssUrl = new URL("./feed.xml", window.location.href).href;
    try {
      await navigator.clipboard.writeText(rssUrl);
      const btn = document.getElementById("copy-rss-btn");
      btn.textContent = "コピー済";
      setTimeout(() => (btn.textContent = "RSSコピー"), 1500);
    } catch (_) {
      window.prompt("Apple Podcasts に登録する RSS URL:", rssUrl);
    }
  });

  try {
    const res = await fetch("./data/vocab.json", { cache: "no-store" });
    const db = await res.json();
    state.items = Array.isArray(db.items) ? db.items : [];
    state.episodes = Array.isArray(db.episodes) ? db.episodes : [];
    const updated = db.updated_at ? db.updated_at.slice(0, 10) : "未更新";
    document.getElementById("meta-line").textContent = `更新: ${updated} · 集積 ${state.items.length}表現`;
  } catch (_) {
    document.getElementById("meta-line").textContent = "データ未生成（先にスクリプトを実行）";
  }

  renderEpisodes();
  renderList();
}

init();
