const MODE_META = {
  news: { label: "Actu Cinéma", icon: "📰", need: "Envoie le sujet d'actu (texte, vocal 🎤, captures 📸 ou script), ou clique sur ⚡ <b>Sujet auto</b>." },
  concept: { label: "Concept UI", icon: "🧠", need: "Quel concept tech dois-je expliquer ? (texte, script, captures 📸 ou ⚡ <b>Sujet auto</b>)." },
  chibi: { label: "Tuto Chibi", icon: "🧑‍💻", need: "Envoie ton script, le nom de l'outil / lien GitHub, plus tes captures d'écran 📸 et icônes ! Je respecte ton script tout en ajoutant les animations Chibi." },
  story3d: { label: "Story 3D Cutaway", icon: "🧊", need: "Quelle histoire ou question « Que se passe-t-il si… » veux-tu en 3D ? (script, captures ou ⚡ <b>Sujet auto</b>)." },
  pop: { label: "Pop Mascotte", icon: "💥", need: "Quel sujet ou script veux-tu vulgariser en style Pop + Mascotte ? (captures et icônes bienvenues 📸)." },
  docu: { label: "Docu Éditorial", icon: "🏛️", need: "Quel sujet documentaire ou script veux-tu traiter (chiffres, contexte, captures 📸) ?" },
  saas: { label: "Produit SaaS", icon: "✨", need: "Décris ton application/service ou envoie ton script (+ captures/logo 📸) et choisis le ratio ci-dessous." },
  montage: { label: "Studio Montage", icon: "✂️", need: "Envoie ta <b>vidéo brute (rush)</b> ici (max 20 Mo sur Telegram, ou un lien Google Drive public) avec tes consignes." },
};

const BOT_COMMANDS = [
  { command: "menu", description: "🎬 Ouvrir le menu visuel des 8 formats" },
  { command: "dossier", description: "📦 Voir le dossier projet en cours" },
  { command: "go", description: "🚀 Lancer la vidéo du dossier en cours" },
  { command: "news", description: "📰 Actu Tech & Cyber (Docu Cinéma)" },
  { command: "concept", description: "🧠 Explication Concept (Apple UI)" },
  { command: "chibi", description: "🧑‍💻 Tuto Outil / GitHub (Blueprint + Chibi)" },
  { command: "story3d", description: "🧊 Story 3D Cutaway (Zack D Films)" },
  { command: "pop", description: "💥 Explicatif Pop + Mascotte" },
  { command: "docu", description: "🏛️ Documentaire Éditorial 1/4–4/4" },
  { command: "saas", description: "✨ Motion Design Produit / SaaS" },
  { command: "montage", description: "✂️ Studio Montage (Rush vidéo réel)" },
  { command: "status", description: "📊 Statut du pipeline cloud" },
  { command: "usage", description: "🔋 Usage IA, quotas & modèle actif" },
  { command: "cancel", description: "❌ Vider le dossier / annuler" },
];

const PERSISTENT_KEYBOARD = {
  keyboard: [
    [{ text: "🎬 Menu Formats" }, { text: "📦 Dossier en cours" }],
    [{ text: "🔋 Usage IA" }, { text: "📊 Statut" }, { text: "❌ Annuler" }],
  ],
  resize_keyboard: true,
  is_persistent: true,
};

const PROJECT_TTL = 21600;
const BRIEF_TTL = 86400;
const HISTORY_TTL = 86400;

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (url.pathname === "/ai/image") {
      return handleAiImage(request, env);
    }

    if (url.pathname.startsWith("/brief/")) {
      return handleBriefRoutes(request, env, url);
    }

    if (request.method === "GET" && url.pathname === "/terms") {
      return new Response(renderLegalPage("terms"), {
        status: 200,
        headers: { "Content-Type": "text/html; charset=utf-8" },
      });
    }
    if (request.method === "GET" && url.pathname === "/privacy") {
      return new Response(renderLegalPage("privacy"), {
        status: 200,
        headers: { "Content-Type": "text/html; charset=utf-8" },
      });
    }
    if (request.method === "GET" && url.pathname === "/tiktok/callback") {
      return new Response(renderTikTokCallbackPage(url), {
        status: 200,
        headers: {
          "Content-Type": "text/html; charset=utf-8",
          "Cache-Control": "no-store",
        },
      });
    }

    if (request.method === "GET") {
      return new Response("Actu Tech Telegram Webhook OK (IA Brain + 8 formats + Reference)", { status: 200 });
    }
    if (request.method !== "POST") {
      return new Response("Method Not Allowed", { status: 405 });
    }

    if (env.TELEGRAM_WEBHOOK_SECRET) {
      const hdr = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
      const auth = request.headers.get("Authorization") || "";
      const bearer = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
      if (hdr !== env.TELEGRAM_WEBHOOK_SECRET && bearer !== env.TELEGRAM_WEBHOOK_SECRET) {
        return new Response("Unauthorized", { status: 401 });
      }
    }

    if (url.pathname === "/setup-menu") {
      const res = await setupBotMenu(env);
      return new Response(JSON.stringify(res), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    const update = await request.json();

    if (update.update_id && env.BOT_STATE) {
      const dedupKey = `upd:${update.update_id}`;
      const seen = await env.BOT_STATE.get(dedupKey);
      if (seen) {
        return new Response("OK", { status: 200 });
      }
      await env.BOT_STATE.put(dedupKey, "1", { expirationTtl: 300 });
    }

    ctx.waitUntil(processTelegramUpdate(update, env));
    return new Response("OK", { status: 200 });
  },

  async scheduled(event, env, ctx) {
    ctx.waitUntil(
      (async () => {
        try {
          if (event.cron === "5 8 * * *") {
            await handleDailyQuotaResetCron(env);
            return;
          }
          const mode = event.cron === "30 16 * * *" ? "concept" : "news";
          await triggerGenerate(env, mode, {});
        } catch (err) {
          console.error("Scheduled error:", err);
          await tgSend(env, `⚠️ Erreur planification (${event.cron || "?"}) : ${escapeHtml(String(err.message || err))}`);
        }
      })()
    );
  },
};

async function processTelegramUpdate(update, env) {
  try {
    if (update.callback_query) {
      await handleCallback(update.callback_query, env);
    } else if (update.message) {
      await handleMessage(update.message, env);
    }
  } catch (err) {
    console.error("Webhook error:", err);
    await tgSend(env, `⚠️ Erreur webhook : ${escapeHtml(String(err.message || err))}`);
  }
}

function isAuthorizedChat(chatId, env) {
  return String(chatId || "") === String(env.TELEGRAM_CHAT_ID || "").trim();
}

function isValidInternalBearer(request, env) {
  const expected = String(env.IMAGE_API_SECRET || env.RUNNER_API_SECRET || env.TELEGRAM_WEBHOOK_SECRET || "").trim();
  const auth = request.headers.get("Authorization") || "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
  return Boolean(expected && token === expected);
}

function escapeHtml(text) {
  return String(text || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function utf8ToBase64(text) {
  const value = String(text || "");
  if (!value) return "";
  const bytes = new TextEncoder().encode(value);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

function bytesToBase64(bytes) {
  if (!bytes || !bytes.length) return "";
  let binary = "";
  const chunk = 8192;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

async function transcribeVoiceInWorker(env, fileId) {
  if (!fileId || !env.TELEGRAM_BOT_TOKEN) return "";
  try {
    const gf = await tgApi(env, "getFile", { file_id: fileId });
    const filePath = gf?.result?.file_path;
    const fileSize = Number(gf?.result?.file_size || 0);
    if (!filePath || fileSize > 6 * 1024 * 1024) return "";

    const dlRes = await fetch(`https://api.telegram.org/file/bot${env.TELEGRAM_BOT_TOKEN}/${filePath}`, {
      signal: AbortSignal.timeout(15000),
    });
    if (!dlRes.ok) return "";
    const buf = await dlRes.arrayBuffer();
    const bytes = new Uint8Array(buf);
    if (!bytes.length) return "";
    const b64 = bytesToBase64(bytes);

    // Primary: Cloudflare Workers AI Whisper large-v3-turbo (fast, handles French accurately)
    if (env.AI) {
      try {
        const res = await env.AI.run("@cf/openai/whisper-large-v3-turbo", {
          audio: b64,
          language: "fr",
          task: "transcribe",
        });
        const txt = String(res?.text || res?.result?.text || "").trim();
        if (txt) return txt;
      } catch {
        // fall through to Gemini
      }
    }

    // Fallback 1: Gemini multimodal audio transcription
    const apiKey = String(env.GEMINI_API_KEY || "").trim();
    if (apiKey) {
      const prompt =
        "Transcris fidèlement et mot à mot cette note vocale en français (instructions de montage ou modification vidéo). " +
        "Retourne uniquement la transcription brute, sans commentaire.";
      for (const model of ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"]) {
        try {
          const resp = await fetch(
            `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(apiKey)}`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              signal: AbortSignal.timeout(15000),
              body: JSON.stringify({
                contents: [
                  {
                    role: "user",
                    parts: [
                      { inline_data: { mime_type: "audio/ogg", data: b64 } },
                      { text: prompt },
                    ],
                  },
                ],
                generationConfig: { temperature: 0.0 },
              }),
            }
          );
          if (!resp.ok) continue;
          const data = await resp.json();
          const parts = data?.candidates?.[0]?.content?.parts || [];
          const txt = parts
            .filter((p) => p?.text && !p.thought)
            .map((p) => p.text)
            .join("")
            .trim();
          if (txt) return txt;
        } catch {
          // try next Gemini model
        }
      }
    }

    // Fallback 2: Cloudflare Workers AI base Whisper
    if (env.AI) {
      try {
        const res = await env.AI.run("@cf/openai/whisper", {
          audio: Array.from(bytes),
        });
        const txt = String(res?.text || "").trim();
        if (txt) return txt;
      } catch {
        // ignore
      }
    }
  } catch {
    // ignore errors and return empty transcript
  }
  return "";
}

function isCircleCiEnabled(env) {
  return Boolean(String(env.CIRCLECI_TOKEN || "").trim() && String(env.CIRCLECI_PROJECT_SLUG || "").trim());
}

async function tgApi(env, method, body) {
  const res = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json();
}

async function tgSend(env, text, extra = {}) {
  const safeText = String(text || "")
    .replace(/<br\s*\/?>/gi, "\n")
    .slice(0, 4000);
  const res = await tgApi(env, "sendMessage", {
    chat_id: env.TELEGRAM_CHAT_ID,
    text: safeText,
    parse_mode: "HTML",
    disable_web_page_preview: true,
    ...extra,
  });
  if (!res?.ok && String(res?.description || "").toLowerCase().includes("parse")) {
    return tgApi(env, "sendMessage", {
      chat_id: env.TELEGRAM_CHAT_ID,
      text: safeText.replace(/<[^>]+>/g, ""),
      disable_web_page_preview: true,
      ...extra,
      parse_mode: undefined,
    });
  }
  return res;
}

/* ==================== Internal Brief / Reference / Last-Video API ==================== */

async function handleBriefRoutes(request, env, url) {
  if (!isValidInternalBearer(request, env)) {
    return new Response("Unauthorized", { status: 401 });
  }
  if (!env.BOT_STATE) {
    return new Response("KV unavailable", { status: 503 });
  }

  const path = url.pathname;
  if (request.method === "POST" && path === "/brief/last-video") {
    const body = await request.json().catch(() => ({}));
    const chatId = String(body.chat_id || env.TELEGRAM_CHAT_ID || "").trim();
    if (body.video_id) {
      const sourceBriefId = String(body.source_brief_id || "").trim();
      const scenesSummary = Array.isArray(body.scenes_summary) ? body.scenes_summary.slice(0, 14) : [];
      await env.BOT_STATE.put(
        `last_video:${chatId}`,
        JSON.stringify({
          video_id: String(body.video_id),
          mode: String(body.mode || ""),
          title: String(body.title || ""),
          source_brief_id: sourceBriefId,
          assets_count: Number(body.assets_count || 0),
          scenes_summary: scenesSummary,
          updated_at: new Date().toISOString(),
        }),
        { expirationTtl: 604800 }
      );
      if (sourceBriefId) {
        await env.BOT_STATE.put(`video_brief:${String(body.video_id)}`, sourceBriefId, {
          expirationTtl: 604800,
        });
      }
    }
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }

  if (request.method === "POST" && path === "/brief/last-publish") {
    const body = await request.json().catch(() => ({}));
    const chatId = String(body.chat_id || env.TELEGRAM_CHAT_ID || "").trim();
    if (body.video_id) {
      await env.BOT_STATE.put(
        `last_publish:${chatId}`,
        JSON.stringify({
          video_id: String(body.video_id),
          title: String(body.title || ""),
          results: body.results || {},
          tiktok_publish_mode: String(body.tiktok_publish_mode || "inbox"),
          updated_at: new Date().toISOString(),
        }),
        { expirationTtl: 604800 }
      );
    }
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }

  if (path === "/brief/ai-usage" && request.method === "POST") {
    const body = await request.json().catch(() => ({}));
    const events = Array.isArray(body.events) ? body.events : [];
    const state = await recordAiUsageEvents(env, events);
    return new Response(JSON.stringify({ ok: Boolean(state), pt_date: state?.pt_date || null }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }

  if (path === "/brief/tiktok-token") {
    if (request.method === "GET") {
      const rt = String((await env.BOT_STATE.get("tiktok_refresh_token")) || "").trim();
      return new Response(JSON.stringify({ refresh_token: rt }), {
        status: 200,
        headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
      });
    }
    if (request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      const rt = String(body.refresh_token || "").trim();
      if (rt) {
        await env.BOT_STATE.put("tiktok_refresh_token", rt, { expirationTtl: 31536000 });
      }
      return new Response(JSON.stringify({ ok: Boolean(rt) }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
  }

  const refMatch = path.match(/^\/brief\/([^/]+)\/reference$/);
  if (request.method === "POST" && refMatch) {
    const briefId = refMatch[1];
    const body = await request.json().catch(() => ({}));
    const rawBrief = await env.BOT_STATE.get(`brief:${briefId}`);
    const brief = rawBrief ? JSON.parse(rawBrief) : {};
    const chatId = String(body.chat_id || brief.chat_id || env.TELEGRAM_CHAT_ID || "").trim();
    const spec = body.reference_spec || {};
    const project = await getProject(env, chatId);
    project.reference_spec = spec;
    if (spec.recommended_mode && MODE_META[spec.recommended_mode]) {
      project.mode = spec.recommended_mode;
    }
    if (spec.aspect_ratio === "16:9" || spec.aspect_ratio === "9:16") {
      project.aspect = spec.aspect_ratio;
    }
    await saveProject(env, chatId, project);
    await appendChatHistory(
      env,
      chatId,
      "assistant",
      `[Analyse vidéo modèle terminée] Format conseillé : ${spec.recommended_mode || "?"}. ` +
        `Style : ${spec.style_summary_fr || ""}. ` +
        `Éléments demandés à l'utilisateur : ${(spec.needed_from_user || []).join(", ")}`
    );
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }

  const getMatch = path.match(/^\/brief\/([^/]+)$/);
  if (request.method === "GET" && getMatch) {
    const raw = await env.BOT_STATE.get(`brief:${getMatch[1]}`);
    if (!raw) {
      return new Response(JSON.stringify({ error: "Not Found" }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      });
    }
    return new Response(raw, {
      status: 200,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  }

  return new Response("Not Found", { status: 404 });
}

/* ==================== KV Project, Assets & Conversation History ==================== */

function emptyProject(mode = "") {
  return {
    mode: mode && MODE_META[mode] ? mode : "",
    aspect: mode === "saas" ? "16:9" : "9:16",
    topic: "",
    user_script: "",
    creative_notes: "",
    script_docs: [],
    voice_file_ids: [],
    voice_transcripts: [],
    rush_file_id: "",
    rush_url: "",
    reference_video_file_id: "",
    reference_video_url: "",
    reference_spec: null,
    updated_at: new Date().toISOString(),
  };
}

async function getProject(env, chatId) {
  if (!env.BOT_STATE) return emptyProject();
  const raw = await env.BOT_STATE.get(`project:${chatId}`);
  if (!raw) return emptyProject();
  try {
    return { ...emptyProject(), ...JSON.parse(raw) };
  } catch {
    return emptyProject();
  }
}

async function saveProject(env, chatId, project) {
  if (!env.BOT_STATE) return;
  project.updated_at = new Date().toISOString();
  await env.BOT_STATE.put(`project:${chatId}`, JSON.stringify(project), { expirationTtl: PROJECT_TTL });
}

async function saveProjectAsset(env, chatId, msgId, asset) {
  if (!env.BOT_STATE || !asset?.file_id) return;
  await env.BOT_STATE.put(`asset:${chatId}:${msgId}`, JSON.stringify(asset), { expirationTtl: PROJECT_TTL });
}

async function listProjectAssets(env, chatId) {
  if (!env.BOT_STATE) return [];
  const prefix = `asset:${chatId}:`;
  const listRes = await env.BOT_STATE.list({ prefix, limit: 30 });
  const rawItems = await Promise.all((listRes.keys || []).map((k) => env.BOT_STATE.get(k.name)));
  const parsed = [];
  const seenFileIds = new Set();
  for (const r of rawItems) {
    if (!r) continue;
    try {
      const obj = JSON.parse(r);
      if (obj?.file_id && !seenFileIds.has(obj.file_id)) {
        seenFileIds.add(obj.file_id);
        parsed.push(obj);
      }
    } catch {
      // ignore corrupted entry
    }
  }
  parsed.sort((a, b) => Number(a.ts || 0) - Number(b.ts || 0));
  return parsed.slice(0, 16);
}

async function clearProject(env, chatId, clearHistory = false, excludeMsgId = null) {
  if (!env.BOT_STATE) return;
  await env.BOT_STATE.delete(`project:${chatId}`);
  const keepKey = excludeMsgId ? `asset:${chatId}:${excludeMsgId}` : "";
  let cursor = undefined;
  do {
    const listRes = await env.BOT_STATE.list({ prefix: `asset:${chatId}:`, limit: 100, cursor });
    const toDelete = (listRes.keys || [])
      .map((k) => k.name)
      .filter((name) => !keepKey || name !== keepKey);
    if (toDelete.length) {
      await Promise.all(toDelete.map((name) => env.BOT_STATE.delete(name)));
    }
    cursor = listRes.list_complete ? undefined : listRes.cursor;
  } while (cursor);
  if (clearHistory) {
    await env.BOT_STATE.delete(`chat_history:${chatId}`);
  }
}

async function getChatHistory(env, chatId) {
  if (!env.BOT_STATE) return [];
  const raw = await env.BOT_STATE.get(`chat_history:${chatId}`);
  if (!raw) return [];
  try {
    const arr = JSON.parse(raw);
    if (!Array.isArray(arr)) return [];
    const cutoff = Date.now() - 3 * 60 * 60 * 1000;
    return arr.filter((h) => !h?.ts || Number(h.ts) >= cutoff).slice(-20);
  } catch {
    return [];
  }
}

async function appendChatHistory(env, chatId, role, text) {
  if (!env.BOT_STATE || !text) return;
  const hist = await getChatHistory(env, chatId);
  hist.push({ role, text: String(text).slice(0, 1200), ts: Date.now() });
  await env.BOT_STATE.put(`chat_history:${chatId}`, JSON.stringify(hist.slice(-20)), { expirationTtl: HISTORY_TTL });
}

async function getLastVideo(env, chatId) {
  if (!env.BOT_STATE) return null;
  const raw = await env.BOT_STATE.get(`last_video:${chatId}`);
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

async function getLastPublish(env, chatId) {
  if (!env.BOT_STATE) return null;
  const raw = await env.BOT_STATE.get(`last_publish:${chatId}`);
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

function emptyRevSession(videoId) {
  return {
    video_id: String(videoId || ""),
    feedback_texts: [],
    voice_file_ids: [],
    voice_transcripts: [],
    updated_at: Date.now(),
  };
}

async function getRevSession(env, chatId) {
  if (!env.BOT_STATE) return null;
  const raw = await env.BOT_STATE.get(`rev_session:${chatId}`);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || !parsed.video_id) return null;
    return {
      video_id: String(parsed.video_id),
      feedback_texts: Array.isArray(parsed.feedback_texts) ? parsed.feedback_texts : [],
      voice_file_ids: Array.isArray(parsed.voice_file_ids) ? parsed.voice_file_ids : [],
      voice_transcripts: Array.isArray(parsed.voice_transcripts) ? parsed.voice_transcripts : [],
      updated_at: Number(parsed.updated_at || Date.now()),
    };
  } catch {
    return null;
  }
}

async function saveRevSession(env, chatId, session) {
  if (!env.BOT_STATE) return;
  session.updated_at = Date.now();
  await env.BOT_STATE.put(`rev_session:${chatId}`, JSON.stringify(session), { expirationTtl: HISTORY_TTL });
}

async function saveRevAsset(env, chatId, msgId, meta) {
  if (!env.BOT_STATE) return;
  await env.BOT_STATE.put(`rev_asset:${chatId}:${msgId}`, JSON.stringify(meta), { expirationTtl: HISTORY_TTL });
}

async function listRevAssets(env, chatId) {
  if (!env.BOT_STATE) return [];
  const items = [];
  let cursor;
  do {
    const listRes = await env.BOT_STATE.list({ prefix: `rev_asset:${chatId}:`, cursor });
    const fetched = await Promise.all(listRes.keys.map((k) => env.BOT_STATE.get(k.name)));
    for (const raw of fetched) {
      if (!raw) continue;
      try {
        items.push(JSON.parse(raw));
      } catch {}
    }
    cursor = listRes.list_complete ? undefined : listRes.cursor;
  } while (cursor);
  items.sort((a, b) => (a.ts || 0) - (b.ts || 0));
  return items;
}

async function clearRevSession(env, chatId) {
  if (!env.BOT_STATE) return;
  await env.BOT_STATE.delete(`rev_session:${chatId}`);
  let cursor;
  do {
    const listRes = await env.BOT_STATE.list({ prefix: `rev_asset:${chatId}:`, cursor });
    const names = listRes.keys.map((k) => k.name);
    if (names.length) {
      await Promise.all(names.map((name) => env.BOT_STATE.delete(name)));
    }
    cursor = listRes.list_complete ? undefined : listRes.cursor;
  } while (cursor);
}

function summarizeRevSessionHtml(session, revAssets) {
  const nShots = revAssets.length;
  const nVoices = (session.voice_file_ids || []).length;
  const transcripts = Array.isArray(session.voice_transcripts) ? session.voice_transcripts.filter(Boolean) : [];
  const txt = (session.feedback_texts || []).join("\n").trim();
  const lines = [`✏️ <b>Modifications en préparation</b> — <code>[VID:${escapeHtml(session.video_id)}]</code>`];
  lines.push(`• Captures d'écran d'erreur : ${nShots}`);
  lines.push(`• Notes vocales : ${nVoices}`);
  transcripts.slice(0, 4).forEach((t, idx) => {
    const cleanT = String(t).trim();
    lines.push(`• 🎤 Vocal #${idx + 1} compris : <i>« ${escapeHtml(cleanT.slice(0, 240))}${cleanT.length > 240 ? "…" : ""} »</i>`);
  });
  if (txt) {
    lines.push(`• Instructions écrites : <i>${escapeHtml(txt.slice(0, 180))}${txt.length > 180 ? "…" : ""}</i>`);
  }
  lines.push(`\nAjoute d'autres captures 📸, un texte ✍️ ou une note vocale 🎤, puis clique sur <b>🚀 Appliquer les corrections</b>.`);
  return lines.join("\n");
}

function buildRevSessionKeyboard() {
  return {
    inline_keyboard: [
      [
        { text: "🚀 Appliquer les corrections", callback_data: "rev_launch" },
        { text: "❌ Annuler la modif", callback_data: "rev_cancel" },
      ],
    ],
  };
}

function projectHasLaunchableContent(project, assets) {
  return Boolean(
    project.user_script ||
      project.topic ||
      (project.script_docs && project.script_docs.length) ||
      (project.voice_file_ids && project.voice_file_ids.length) ||
      assets.length ||
      project.rush_file_id ||
      project.rush_url
  );
}

function summarizeProjectHtml(project, assets) {
  const modeKey = project.mode || "chibi";
  const meta = MODE_META[modeKey] || { icon: "🎬", label: modeKey };
  const nShots = assets.filter((a) => a.kind !== "icon").length;
  const nIcons = assets.filter((a) => a.kind === "icon").length;
  const lines = [`📦 <b>Dossier projet actuel</b>`];
  lines.push(`• Format : ${meta.icon} <b>${escapeHtml(meta.label)}</b> (${escapeHtml(project.aspect || "9:16")})`);
  if (project.user_script) {
    lines.push(`• Script fidèle + créatif : <i>${escapeHtml(project.user_script.slice(0, 130))}${project.user_script.length > 130 ? "…" : ""}</i>`);
  } else if (project.topic) {
    lines.push(`• Sujet : <i>${escapeHtml(project.topic.slice(0, 130))}</i>`);
  }
  if (project.script_docs?.length) {
    const docNames = project.script_docs.map((d) => escapeHtml(d.filename || "script.pdf")).join(", ");
    lines.push(`• Document(s) script : <b>${project.script_docs.length}</b> (${docNames})`);
  }
  if (project.creative_notes) {
    lines.push(`• Notes créatives : <i>${escapeHtml(project.creative_notes.slice(0, 110))}</i>`);
  }
  if (nShots || nIcons) {
    lines.push(`• Médias joints : <b>${nShots}</b> capture(s) • <b>${nIcons}</b> icône(s)`);
  }
  if (project.voice_file_ids?.length) {
    lines.push(`• Notes vocales : <b>${project.voice_file_ids.length}</b>`);
    if (project.voice_transcripts?.length) {
      const vt = String(project.voice_transcripts[project.voice_transcripts.length - 1] || "").trim();
      if (vt) lines.push(`  <i>« ${escapeHtml(vt.slice(0, 160))}${vt.length > 160 ? "…" : ""} »</i>`);
    }
  }
  if (project.rush_file_id || project.rush_url) {
    lines.push(`• Rush vidéo : ✅ prêt`);
  }
  if (project.reference_spec?.style_summary_fr) {
    lines.push(`• Modèle analysé : ✅ ${escapeHtml(String(project.reference_spec.style_summary_fr).slice(0, 100))}`);
  }
  return lines.join("\n");
}

function buildProjectKeyboard(project, assets) {
  const mode = project.mode || "chibi";
  const rows = [];
  if (mode === "saas") {
    const l16 = project.aspect === "16:9" ? "✅ 16:9 Paysage" : "📺 16:9 Paysage";
    const l9 = project.aspect === "9:16" ? "✅ 9:16 Vertical" : "📱 9:16 Vertical";
    rows.push([
      { text: l16, callback_data: "w_aspect:saas:16:9" },
      { text: l9, callback_data: "w_aspect:saas:9:16" },
    ]);
  }
  if (projectHasLaunchableContent(project, assets)) {
    const lbl = MODE_META[mode] ? MODE_META[mode].label : mode;
    rows.push([{ text: `🚀 Lancer (${lbl})`, callback_data: "p_launch" }]);
  } else if (mode !== "montage") {
    rows.push([{ text: "⚡ Sujet auto", callback_data: "w_auto" }]);
  }
  if (project.reference_video_file_id || project.reference_video_url) {
    rows.push([{ text: "🔎 Analyser cette vidéo modèle", callback_data: "p_ref_analyze" }]);
  }
  rows.push([
    { text: "🎨 Changer format", callback_data: "p_modes" },
    { text: "🧹 Vider dossier", callback_data: "p_reset" },
  ]);
  return { inline_keyboard: rows };
}

/* ==================== Menus & CircleCI Triggers ==================== */

function buildFormatMenuInline() {
  return {
    inline_keyboard: [
      [
        { text: "📰 Actu Cinéma", callback_data: "fmt:news" },
        { text: "🧠 Concept UI", callback_data: "fmt:concept" },
      ],
      [
        { text: "🧑‍💻 Tuto Chibi", callback_data: "fmt:chibi" },
        { text: "🧊 Story 3D", callback_data: "fmt:story3d" },
      ],
      [
        { text: "💥 Pop Mascotte", callback_data: "fmt:pop" },
        { text: "🏛️ Docu Édito", callback_data: "fmt:docu" },
      ],
      [
        { text: "✨ Produit SaaS", callback_data: "fmt:saas" },
        { text: "✂️ Montage Rush", callback_data: "fmt:montage" },
      ],
    ],
  };
}

async function sendMainMenu(env, customLead = "") {
  const synced = env.BOT_STATE ? await env.BOT_STATE.get("menu_cmds_v3") : null;
  if (!synced) {
    const res = await tgApi(env, "setMyCommands", { commands: BOT_COMMANDS }).catch(() => null);
    if (res?.ok && env.BOT_STATE) {
      await env.BOT_STATE.put("menu_cmds_v3", "1", { expirationTtl: 86400 });
    }
  }
  await tgSend(
    env,
    customLead ||
      "🎬 <b>Studio Actu Tech — Producteur IA prêt !</b>\n\n" +
        "Parle-moi librement, envoie un <b>script + plusieurs captures/icônes</b>, ou envoie une <b>vidéo modèle</b>.\n" +
        "Tu peux aussi choisir directement un des 8 formats ci-dessous :",
    { reply_markup: PERSISTENT_KEYBOARD }
  );
  return tgSend(env, "📌 <b>Les 8 formats disponibles :</b>", {
    reply_markup: buildFormatMenuInline(),
  });
}

async function setupBotMenu(env) {
  const cmdRes = await tgApi(env, "setMyCommands", { commands: BOT_COMMANDS });
  await sendMainMenu(env);
  return { ok: true, setMyCommands: cmdRes };
}

async function triggerCircleCi(env, parameters) {
  const slug = String(env.CIRCLECI_PROJECT_SLUG || "").trim();
  const token = String(env.CIRCLECI_TOKEN || "").trim();
  const branch = String(env.GITHUB_BRANCH || "main").trim() || "main";

  const res = await fetch(`https://circleci.com/api/v2/project/${slug}/pipeline`, {
    method: "POST",
    headers: {
      "Circle-Token": token,
      "Content-Type": "application/json",
      Accept: "application/json",
      "User-Agent": "actu-tech-telegram-worker",
    },
    body: JSON.stringify({ branch, parameters }),
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`CircleCI trigger failed (${res.status}): ${txt.slice(0, 300)}`);
  }
  return res.json();
}

async function cancelRunningCircleCiWorkflows(env) {
  if (!isCircleCiEnabled(env)) {
    return { cancelled: [], checked: 0, error: "CircleCI non configuré" };
  }
  const slug = String(env.CIRCLECI_PROJECT_SLUG || "").trim();
  const token = String(env.CIRCLECI_TOKEN || "").trim();
  const headers = {
    "Circle-Token": token,
    Accept: "application/json",
    "User-Agent": "actu-tech-telegram-worker",
  };
  try {
    const pRes = await fetch(`https://circleci.com/api/v2/project/${slug}/pipeline`, {
      headers,
      signal: AbortSignal.timeout(10000),
    });
    if (!pRes.ok) {
      return { cancelled: [], checked: 0, error: `HTTP ${pRes.status}` };
    }
    const pJson = await pRes.json();
    const cutoff = Date.now() - 45 * 60 * 1000;
    const recent = (pJson.items || [])
      .filter((p) => !p.created_at || Date.parse(p.created_at) >= cutoff)
      .slice(0, 6);

    const cancelled = [];
    for (const pipe of recent) {
      const wfRes = await fetch(`https://circleci.com/api/v2/pipeline/${pipe.id}/workflow`, {
        headers,
        signal: AbortSignal.timeout(10000),
      });
      if (!wfRes.ok) continue;
      const wfJson = await wfRes.json();
      for (const wf of wfJson.items || []) {
        const st = String(wf.status || "").toLowerCase();
        if (st === "running" || st === "on_hold" || st === "failing" || st === "not_run") {
          const cRes = await fetch(`https://circleci.com/api/v2/workflow/${wf.id}/cancel`, {
            method: "POST",
            headers,
            signal: AbortSignal.timeout(10000),
          });
          if (cRes.ok || cRes.status === 202) {
            cancelled.push({ id: wf.id, name: wf.name || "workflow", number: pipe.number || null });
          }
        }
      }
    }
    return { cancelled, checked: recent.length };
  } catch (err) {
    return { cancelled: [], checked: 0, error: String(err?.message || err).slice(0, 140) };
  }
}

async function createBriefAndTriggerGenerate(env, chatId, project, assets) {
  const mode = project.mode && MODE_META[project.mode] ? project.mode : "chibi";
  const aspect = project.aspect || (mode === "saas" ? "16:9" : "9:16");
  const briefId = `b_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;

  const brief = {
    brief_id: briefId,
    chat_id: String(chatId),
    mode,
    aspect,
    topic: project.topic || "",
    user_script: project.user_script || "",
    creative_notes: project.creative_notes || "",
    script_docs: project.script_docs || [],
    voice_file_ids: project.voice_file_ids || [],
    rush_file_id: project.rush_file_id || "",
    rush_url: project.rush_url || "",
    reference_spec: project.reference_spec || null,
    assets: assets.map((a, idx) => ({
      index: idx + 1,
      file_id: a.file_id,
      kind: a.kind || "screenshot",
      caption: a.caption || "",
      filename: a.filename || "",
      mime: a.mime || "",
    })),
  };

  if (env.BOT_STATE) {
    await env.BOT_STATE.put(`brief:${briefId}`, JSON.stringify(brief), { expirationTtl: BRIEF_TTL });
    await env.BOT_STATE.put(
      `last_brief:${chatId}`,
      JSON.stringify({ brief_id: briefId, mode, ts: Date.now() }),
      { expirationTtl: 604800 }
    );
  }

  await triggerCircleCi(env, {
    action: "generate",
    mode,
    brief_id: briefId,
    topic_b64: utf8ToBase64((project.topic || project.user_script || "").slice(0, 500)),
    aspect,
  });

  await clearRevSession(env, chatId);
  await clearProject(env, chatId, false);
  return { briefId, mode, aspect, brief };
}

async function createRevisionBriefAndTrigger(
  env,
  chatId,
  videoId,
  { feedbackText = "", voiceFileIds = [], voiceTranscripts = [], feedbackImages = [] } = {}
) {
  if (!isCircleCiEnabled(env)) {
    throw new Error("CIRCLECI_TOKEN manquant.");
  }
  let sourceBriefId = "";
  if (env.BOT_STATE && videoId) {
    sourceBriefId = String((await env.BOT_STATE.get(`video_brief:${String(videoId)}`)) || "").trim();
  }
  if (!sourceBriefId) {
    const lastVideo = await getLastVideo(env, chatId);
    if (lastVideo && (!lastVideo.video_id || lastVideo.video_id === String(videoId))) {
      sourceBriefId = String(lastVideo.source_brief_id || "");
      if (!sourceBriefId && env.BOT_STATE) {
        const rawLastBrief = await env.BOT_STATE.get(`last_brief:${chatId}`);
        if (rawLastBrief) {
          try {
            sourceBriefId = String(JSON.parse(rawLastBrief)?.brief_id || "");
          } catch {}
        }
      }
    }
  }

  const briefId = `rev_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
  const cleanVoices = Array.isArray(voiceFileIds) ? voiceFileIds.filter(Boolean).slice(0, 6) : [];
  const cleanTranscripts = Array.isArray(voiceTranscripts)
    ? voiceTranscripts.map((t) => String(t || "").trim()).filter(Boolean).slice(0, 6)
    : [];
  const cleanImages = (Array.isArray(feedbackImages) ? feedbackImages : []).slice(0, 8).map((a, idx) => ({
    index: idx + 1,
    file_id: a.file_id,
    caption: a.caption || "",
    filename: a.filename || "",
    mime: a.mime || "",
    ts: a.ts || 0,
  }));

  const brief = {
    brief_id: briefId,
    chat_id: String(chatId),
    video_id: String(videoId),
    source_brief_id: sourceBriefId,
    feedback_text: String(feedbackText || "").trim(),
    voice_file_ids: cleanVoices,
    voice_transcripts: cleanTranscripts,
    feedback_images: cleanImages,
  };

  if (env.BOT_STATE) {
    await env.BOT_STATE.put(`brief:${briefId}`, JSON.stringify(brief), { expirationTtl: BRIEF_TTL });
  }

  const fallbackFb = [brief.feedback_text, ...cleanTranscripts].filter(Boolean).join("\n").slice(0, 500);
  await triggerCircleCi(env, {
    action: "revise",
    video_id: String(videoId),
    brief_id: briefId,
    feedback_b64: utf8ToBase64(fallbackFb),
    voice_file_id: cleanVoices[0] || "",
  });

  await clearRevSession(env, chatId);
  return { briefId, brief };
}

async function createBriefAndTriggerReference(env, chatId, project) {
  const briefId = `ref_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
  const brief = {
    brief_id: briefId,
    chat_id: String(chatId),
    topic: project.topic || "",
    creative_notes: project.creative_notes || "",
    reference_video_file_id: project.reference_video_file_id || project.rush_file_id || "",
    reference_video_url: project.reference_video_url || project.rush_url || "",
  };
  if (env.BOT_STATE) {
    await env.BOT_STATE.put(`brief:${briefId}`, JSON.stringify(brief), { expirationTtl: BRIEF_TTL });
  }
  await triggerCircleCi(env, {
    action: "analyze_reference",
    brief_id: briefId,
    rush_file_id: brief.reference_video_file_id,
    rush_url_b64: utf8ToBase64(brief.reference_video_url),
  });
  return briefId;
}

async function triggerGenerate(env, mode, opts = {}) {
  const topic = typeof opts === "string" ? opts : String(opts.topic || "");
  if (!isCircleCiEnabled(env)) {
    throw new Error("CIRCLECI_TOKEN ou CIRCLECI_PROJECT_SLUG manquant.");
  }
  return triggerCircleCi(env, {
    action: "generate",
    mode,
    topic_b64: utf8ToBase64(topic),
    media_file_id: opts.media_file_id || "",
    rush_file_id: opts.rush_file_id || "",
    rush_url_b64: utf8ToBase64(opts.rush_url || ""),
    voice_file_id: opts.voice_file_id || "",
    aspect: opts.aspect || "",
  });
}

async function triggerAction(env, action, payload) {
  if (!isCircleCiEnabled(env)) {
    throw new Error("CIRCLECI_TOKEN manquant.");
  }
  if (action === "publish_video") {
    const params = { action: "publish", video_id: payload.video_id };
    if (payload.platforms) params.platforms = String(payload.platforms).trim();
    return triggerCircleCi(env, params);
  }
  if (action === "reject_video") {
    return triggerCircleCi(env, { action: "reject", video_id: payload.video_id });
  }
  if (action === "revise_video") {
    return triggerCircleCi(env, {
      action: "revise",
      video_id: payload.video_id,
      feedback_b64: utf8ToBase64(payload.feedback_text || ""),
      voice_file_id: payload.voice_file_id || "",
    });
  }
  throw new Error(`Action CircleCI inconnue : ${action}`);
}

async function handleStatus(env) {
  if (!isCircleCiEnabled(env)) {
    await tgSend(env, "⚙️ CircleCI non configuré dans les secrets du Worker.");
    return;
  }
  const slug = String(env.CIRCLECI_PROJECT_SLUG || "").trim();
  const token = String(env.CIRCLECI_TOKEN || "").trim();
  const res = await fetch(`https://circleci.com/api/v2/project/${slug}/pipeline`, {
    headers: { "Circle-Token": token, Accept: "application/json", "User-Agent": "actu-tech-telegram-worker" },
  });
  if (!res.ok) {
    await tgSend(env, `🟡 CircleCI HTTP <code>${res.status}</code>.`);
    return;
  }
  const data = await res.json();
  const latest = (data.items || [])[0];
  const latestTxt = latest ? `#${latest.number} • ${latest.state} (${latest.created_at})` : "aucun pipeline";
  await tgSend(
    env,
    `🟢 <b>Mode CircleCI + Producteur IA actif</b>\n` +
      `• Dernier pipeline : <code>${escapeHtml(latestTxt)}</code>\n` +
      `• Crons auto : <b>11h00</b> (Actu) et <b>17h30</b> (Concept) UTC+1`
  );
}

/* ==================== AI Producer Brain (Gemini API + Cloudflare Workers AI fallback) ==================== */

function extractJsonObject(raw) {
  const txt = String(raw || "").trim().replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/, "");
  const start = txt.indexOf("{");
  const end = txt.lastIndexOf("}");
  if (start !== -1 && end > start) {
    return JSON.parse(txt.slice(start, end + 1));
  }
  return JSON.parse(txt);
}

/* ==================== AI Usage & Quota Monitoring ==================== */

const AI_MODELS_CATALOG = [
  { id: "gemini-4-hydrogen", label: "Gemini 4 Hydrogen", role: "Vidéo #1", defaultLimit: 20 },
  { id: "gemini-3.5-flash", label: "Gemini 3.5 Flash", role: "Vidéo #2 / QA #1", defaultLimit: null },
  { id: "gemini-3-flash-preview", label: "Gemini 3 Flash", role: "Vidéo #3", defaultLimit: 20 },
  { id: "gemini-3.5-flash-lite", label: "Gemini 3.5 Flash-Lite", role: "Chat #1 / Relais", defaultLimit: null },
  { id: "gemini-3.1-flash-lite", label: "Gemini 3.1 Flash-Lite", role: "Chat #2 / Relais", defaultLimit: null },
];
const VIDEO_MODEL_CHAIN = [
  "gemini-4-hydrogen",
  "gemini-3.5-flash",
  "gemini-3-flash-preview",
  "gemini-3.5-flash-lite",
  "gemini-3.1-flash-lite",
];
const QA_MODEL_CHAIN = [
  "gemini-3.5-flash",
  "gemini-3.5-flash-lite",
  "gemini-3.1-flash-lite",
  "gemini-3-flash-preview",
];
const CHAT_MODEL_CHAIN = [
  "gemini-3.5-flash-lite",
  "gemini-3.1-flash-lite",
  "gemini-3.5-flash",
  "gemini-3-flash-preview",
];

function getPacificQuotaWindow(now = new Date()) {
  const ptDate = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Los_Angeles",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Los_Angeles",
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(now);
  const byType = Object.fromEntries(parts.map((p) => [p.type, Number(p.value || 0)]));
  const secElapsed = ((byType.hour % 24) * 3600) + (byType.minute * 60) + byType.second;
  const secLeft = Math.max(60, 86400 - secElapsed);
  const resetDate = new Date(now.getTime() + secLeft * 1000);
  const resetParis = new Intl.DateTimeFormat("fr-FR", {
    timeZone: "Europe/Paris",
    hour: "2-digit",
    minute: "2-digit",
  }).format(resetDate);
  const hLeft = Math.floor(secLeft / 3600);
  const mLeft = Math.floor((secLeft % 3600) / 60);
  const countdown = hLeft > 0 ? `${hLeft}h ${String(mLeft).padStart(2, "0")}m` : `${mLeft} min`;
  return { ptDate, secLeft, resetIso: resetDate.toISOString(), resetParis, countdown };
}

function emptyAiUsageState(ptDate) {
  return {
    pt_date: ptDate,
    models: {},
    last_video_model: "",
    last_video_at: "",
    last_qa_model: "",
    last_qa_at: "",
    last_chat_model: "",
    last_chat_at: "",
    last_probe_at: "",
    updated_at: new Date().toISOString(),
  };
}

async function getAiUsageState(env, now = new Date()) {
  const { ptDate } = getPacificQuotaWindow(now);
  if (!env.BOT_STATE) return emptyAiUsageState(ptDate);
  const raw = await env.BOT_STATE.get(`ai_usage:${ptDate}`);
  if (!raw) return emptyAiUsageState(ptDate);
  try {
    return { ...emptyAiUsageState(ptDate), ...JSON.parse(raw), pt_date: ptDate };
  } catch {
    return emptyAiUsageState(ptDate);
  }
}

function parseGoogleQuotaError(rawText) {
  const txt = String(rawText || "");
  const mLim = txt.match(/limit:\s*(\d+)/i) || txt.match(/"quotaValue"\s*:\s*"(\d+)"/i);
  const limit = mLim ? Number(mLim[1]) : null;
  let retryDelaySec = null;
  const mDel = txt.match(/"retryDelay"\s*:\s*"(\d+)s"/i);
  if (mDel) {
    retryDelaySec = Number(mDel[1]);
  } else {
    const mHms = txt.match(/retry in\s+(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?/i);
    if (mHms && (mHms[1] || mHms[2] || mHms[3])) {
      retryDelaySec =
        Number(mHms[1] || 0) * 3600 + Number(mHms[2] || 0) * 60 + Math.floor(Number(mHms[3] || 0));
    }
  }
  return { limit, retryDelaySec };
}

async function recordAiUsageEvents(env, events, now = new Date()) {
  if (!env.BOT_STATE || !Array.isArray(events) || !events.length) return null;
  const win = getPacificQuotaWindow(now);
  const state = await getAiUsageState(env, now);
  const nowIso = now.toISOString();

  for (const ev of events) {
    const model = String(ev?.model || "").trim();
    if (!model) continue;
    const role = String(ev?.role || "chat").trim();
    const status = Number(ev?.status || 0);
    const prev = state.models[model] || {
      requests: 0,
      ok: 0,
      errors_429: 0,
      limit: null,
      exhausted: false,
      retry_at: "",
      last_status: 0,
      last_used_at: "",
    };
    prev.requests += 1;
    prev.last_status = status;
    prev.last_used_at = nowIso;
    if (ev?.limit !== null && ev?.limit !== undefined && !Number.isNaN(Number(ev.limit))) {
      prev.limit = Number(ev.limit);
    }
    if (status === 200) {
      prev.ok += 1;
      prev.exhausted = false;
      prev.retry_at = "";
      if (role === "video") {
        state.last_video_model = model;
        state.last_video_at = nowIso;
      } else if (role === "qa") {
        state.last_qa_model = model;
        state.last_qa_at = nowIso;
      } else if (role === "chat") {
        state.last_chat_model = model;
        state.last_chat_at = nowIso;
      }
      if (role === "probe") state.last_probe_at = nowIso;
    } else if (status === 429) {
      prev.errors_429 += 1;
      prev.exhausted = true;
      const delaySec = Number(ev?.retry_delay_sec || 0);
      prev.retry_at =
        delaySec > 0 ? new Date(now.getTime() + delaySec * 1000).toISOString() : win.resetIso;
      if (role === "probe") state.last_probe_at = nowIso;
    }
    state.models[model] = prev;
  }

  state.updated_at = nowIso;
  await env.BOT_STATE.put(`ai_usage:${win.ptDate}`, JSON.stringify(state), { expirationTtl: 172800 });
  return state;
}

function pickActiveModel(state, chain, nowMs = Date.now()) {
  const modelsMap = state?.models || {};
  for (const id of chain) {
    const rec = modelsMap[id];
    const isBlocked =
      rec &&
      rec.exhausted &&
      (!rec.retry_at || Date.parse(rec.retry_at) > nowMs);
    if (!isBlocked) return id;
  }
  return chain[chain.length - 1];
}

async function probeGeminiModel(apiKey, modelId) {
  try {
    const resp = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(modelId)}:generateContent?key=${encodeURIComponent(apiKey)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: AbortSignal.timeout(12000),
        body: JSON.stringify({
          contents: [{ role: "user", parts: [{ text: "OK" }] }],
          generationConfig: { maxOutputTokens: 2, temperature: 0 },
        }),
      }
    );
    if (resp.ok) {
      return { model: modelId, role: "probe", status: 200 };
    }
    const errTxt = await resp.text().catch(() => "");
    if (resp.status === 429) {
      const parsed = parseGoogleQuotaError(errTxt);
      return {
        model: modelId,
        role: "probe",
        status: 429,
        limit: parsed.limit,
        retry_delay_sec: parsed.retryDelaySec,
      };
    }
    return { model: modelId, role: "probe", status: resp.status };
  } catch {
    return { model: modelId, role: "probe", status: 0 };
  }
}

function formatParisTime(iso) {
  if (!iso) return "";
  try {
    return new Intl.DateTimeFormat("fr-FR", {
      timeZone: "Europe/Paris",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return "";
  }
}

function buildUsageBar(used, limit) {
  if (!limit || limit <= 0) return "";
  const pct = Math.min(1, Math.max(0, used / limit));
  const filled = Math.round(pct * 8);
  return ` [${"▓".repeat(filled)}${"░".repeat(8 - filled)}]`;
}

function formatUsageDashboardHtml(state, env, now = new Date()) {
  const win = getPacificQuotaWindow(now);
  const nowMs = now.getTime();
  const activeVideo = pickActiveModel(state, VIDEO_MODEL_CHAIN, nowMs);
  const activeQa = pickActiveModel(state, QA_MODEL_CHAIN, nowMs);
  const activeChat = String(env.GEMINI_MODEL || "").trim() || pickActiveModel(state, CHAT_MODEL_CHAIN, nowMs);

  const lines = [
    `🔋 <b>Usage IA & Modèles actifs</b>`,
    `📅 Fenêtre quota : <code>${escapeHtml(win.ptDate)}</code> (PT)`,
    ``,
    `⚡ <b>En place en ce moment :</b>`,
    `• 🎬 Vidéo : <code>${escapeHtml(activeVideo)}</code>`,
    `• 👁️ Vision QA : <code>${escapeHtml(activeQa)}</code>`,
    `• 💬 Chat Telegram : <code>${escapeHtml(activeChat)}</code>`,
    ``,
    `📊 <b>État & compteur du jour :</b>`,
  ];

  for (const spec of AI_MODELS_CATALOG) {
    const rec = state?.models?.[spec.id] || {};
    const okCount = Number(rec.ok || 0);
    const reqCount = Number(rec.requests || 0);
    const lim = rec.limit !== undefined && rec.limit !== null ? Number(rec.limit) : spec.defaultLimit;
    const blocked = rec.exhausted && (!rec.retry_at || Date.parse(rec.retry_at) > nowMs);
    let badge = "🟢 Dispo";
    if (blocked) {
      let remTxt = win.countdown;
      if (rec.retry_at) {
        const diffMs = Math.max(60000, Date.parse(rec.retry_at) - nowMs);
        const h = Math.floor(diffMs / 3600000);
        const m = Math.floor((diffMs % 3600000) / 60000);
        remTxt = h > 0 ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
      }
      badge = `🔴 Épuisé (reset ${remTxt})`;
    } else if (lim && okCount >= Math.max(1, lim - 3)) {
      badge = "🟠 Presque plein";
    }
    const countTxt = lim ? `${okCount}/${lim} req${buildUsageBar(okCount, lim)}` : `${reqCount} req`;
    lines.push(`• <b>${escapeHtml(spec.label)}</b> (${escapeHtml(spec.role)}) : ${badge} • <code>${countTxt}</code>`);
  }

  const histLines = [];
  if (state?.last_video_model) {
    histLines.push(`• Dernière vidéo : <code>${escapeHtml(state.last_video_model)}</code> (${formatParisTime(state.last_video_at)})`);
  }
  if (state?.last_qa_model) {
    histLines.push(`• Dernier QA : <code>${escapeHtml(state.last_qa_model)}</code> (${formatParisTime(state.last_qa_at)})`);
  }
  if (state?.last_chat_model) {
    histLines.push(`• Dernier chat : <code>${escapeHtml(state.last_chat_model)}</code> (${formatParisTime(state.last_chat_at)})`);
  }
  if (histLines.length) {
    lines.push("", "🕒 <b>Derniers appels enregistrés :</b>", ...histLines);
  }

  lines.push(
    "",
    `🔄 <b>Renouvellement :</b> dans <b>${escapeHtml(win.countdown)}</b> (~${escapeHtml(win.resetParis)} heure de Paris)`,
    `🔔 Vérification automatique chaque matin à <b>09h05</b>.`
  );
  if (state?.last_probe_at) {
    lines.push(`🧪 <i>Dernier test API en direct : ${formatParisTime(state.last_probe_at)}</i>`);
  }
  return lines.join("\n");
}

function buildUsageKeyboard() {
  return {
    inline_keyboard: [
      [
        { text: "🔄 Actualiser", callback_data: "usage_refresh" },
        { text: "🧪 Tester API en direct", callback_data: "usage_probe" },
      ],
    ],
  };
}

async function handleUsageMenu(env, editMessageId = null) {
  const state = await getAiUsageState(env);
  const text = formatUsageDashboardHtml(state, env);
  const markup = buildUsageKeyboard();
  if (editMessageId) {
    await tgApi(env, "editMessageText", {
      chat_id: env.TELEGRAM_CHAT_ID,
      message_id: editMessageId,
      text,
      parse_mode: "HTML",
      disable_web_page_preview: true,
      reply_markup: markup,
    }).catch(() => {});
    return;
  }
  await tgSend(env, text, { reply_markup: markup });
}

async function handleLiveUsageProbe(env, editMessageId = null) {
  const apiKey = String(env.GEMINI_API_KEY || "").trim();
  if (!apiKey) {
    await tgSend(env, "⚠️ Clé <code>GEMINI_API_KEY</code> absente sur le Worker.");
    return;
  }
  const targets = ["gemini-4-hydrogen", "gemini-3.5-flash", "gemini-3-flash-preview", "gemini-3.5-flash-lite"];
  const results = await Promise.all(targets.map((m) => probeGeminiModel(apiKey, m)));
  const validEvents = results.filter((r) => r.status === 200 || r.status === 429);
  if (validEvents.length) {
    await recordAiUsageEvents(env, validEvents);
  }
  await handleUsageMenu(env, editMessageId);
}

async function handleDailyQuotaResetCron(env) {
  const apiKey = String(env.GEMINI_API_KEY || "").trim();
  if (!apiKey) return;
  const primary = await probeGeminiModel(apiKey, "gemini-4-hydrogen");
  const events = primary.status === 200 || primary.status === 429 ? [primary] : [];
  if (primary.status === 429) {
    const sec = await probeGeminiModel(apiKey, "gemini-3.5-flash");
    if (sec.status === 200 || sec.status === 429) events.push(sec);
  }
  const state = (events.length ? await recordAiUsageEvents(env, events) : null) || (await getAiUsageState(env));
  const activeVideo = pickActiveModel(state, VIDEO_MODEL_CHAIN);
  const activeQa = pickActiveModel(state, QA_MODEL_CHAIN);
  const activeChat = pickActiveModel(state, CHAT_MODEL_CHAIN);

  if (primary.status === 200) {
    const rec = state?.models?.["gemini-4-hydrogen"] || {};
    const lim = Number(rec.limit || 20);
    const used = Number(rec.ok || 1);
    const rem = Math.max(0, lim - used);
    await tgSend(
      env,
      `🔋 <b>Quotas Gemini renouvelés !</b>\n\n` +
        `• 🎬 Modèle vidéo actif : <code>${escapeHtml(activeVideo)}</code> ✅ (${rem}/${lim} restants)\n` +
        `• 👁️ Vision QA : <code>${escapeHtml(activeQa)}</code>\n` +
        `• 💬 Chat Telegram : <code>${escapeHtml(activeChat)}</code>\n\n` +
        `Le studio est à 100 % de sa qualité pour tes vidéos du jour !`,
      {
        reply_markup: {
          inline_keyboard: [[{ text: "🔋 Voir Usage IA", callback_data: "usage_menu" }]],
        },
      }
    );
  } else {
    const win = getPacificQuotaWindow();
    await tgSend(
      env,
      `⏳ <b>Quotas Gemini pas encore réinitialisés</b>\n\n` +
        `• <code>gemini-4-hydrogen</code> : HTTP ${primary.status || "?"}\n` +
        `• 🎬 Relais actif maintenant : <code>${escapeHtml(activeVideo)}</code>\n` +
        `• 🔄 Reset estimé dans : <b>${escapeHtml(win.countdown)}</b> (~${escapeHtml(win.resetParis)})`,
      {
        reply_markup: {
          inline_keyboard: [
            [
              { text: "🔋 Voir Usage IA", callback_data: "usage_menu" },
              { text: "🧪 Re-tester", callback_data: "usage_probe" },
            ],
          ],
        },
      }
    );
  }
}

async function callGeminiBrain(env, systemPrompt, history, userTurn) {
  const apiKey = String(env.GEMINI_API_KEY || "").trim();
  if (!apiKey) return null;

  const envModel = String(env.GEMINI_MODEL || "").trim();
  const models = Array.from(
    new Set(
      [
        envModel,
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-3.5-flash",
        "gemini-3-flash-preview",
      ].filter(Boolean)
    )
  );
  const contents = [];
  for (const h of history) {
    contents.push({
      role: h.role === "assistant" ? "model" : "user",
      parts: [{ text: h.text }],
    });
  }
  contents.push({ role: "user", parts: [{ text: userTurn }] });

  const usageEvents = [];
  for (const model of models) {
    try {
      const resp = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(apiKey)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: AbortSignal.timeout(15000),
          body: JSON.stringify({
            systemInstruction: { parts: [{ text: systemPrompt }] },
            contents,
            generationConfig: {
              temperature: 0.35,
              responseMimeType: "application/json",
            },
          }),
        }
      );
      if (!resp.ok) {
        if (resp.status === 429) {
          const errTxt = await resp.text().catch(() => "");
          const parsed = parseGoogleQuotaError(errTxt);
          usageEvents.push({
            model,
            role: "chat",
            status: 429,
            limit: parsed.limit,
            retry_delay_sec: parsed.retryDelaySec,
          });
        }
        continue;
      }
      const data = await resp.json();
      const parts = data?.candidates?.[0]?.content?.parts || [];
      const text = parts
        .filter((p) => p?.text && !p.thought)
        .map((p) => p.text)
        .join("")
        .trim();
      if (text) {
        usageEvents.push({ model, role: "chat", status: 200 });
        await recordAiUsageEvents(env, usageEvents).catch(() => {});
        return extractJsonObject(text);
      }
    } catch {
      // try next model
    }
  }
  if (usageEvents.length) {
    await recordAiUsageEvents(env, usageEvents).catch(() => {});
  }
  return null;
}

async function callWorkersAiBrain(env, systemPrompt, history, userTurn) {
  if (!env.AI) return null;
  const messages = [{ role: "system", content: systemPrompt }];
  for (const h of history) {
    messages.push({ role: h.role === "assistant" ? "assistant" : "user", content: h.text });
  }
  messages.push({ role: "user", content: userTurn });

  for (const model of ["@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/meta/llama-3.1-8b-instruct"]) {
    try {
      const out = await env.AI.run(model, {
        messages,
        max_tokens: 900,
        temperature: 0.45,
      });
      const txt = out?.response || out?.result?.response || "";
      if (txt) return extractJsonObject(txt);
    } catch {
      // fallback model
    }
  }
  return null;
}

function hasExplicitPublishIntent(text) {
  const t = String(text || "").trim();
  if (!t) return false;
  const publishVerb = /\b(publi\w*|republi\w*|envo[iy]\w*|renvo[iy]\w*|post\w*|partag\w*|diffus\w*|relanc\w*|r[ée]essai\w*|retent\w*|mets-la|balance)\b/i;
  return publishVerb.test(t);
}

function hasExplicitRejectIntent(text) {
  const t = String(text || "").trim();
  if (!t) return false;
  return /\b(rejet\w*|supprim\w*|effac\w*|jette\w*|poubelle|annul\w*)\b/i.test(t);
}

function hasExplicitRevisionIntent(text) {
  const t = String(text || "").trim();
  if (!t) return false;
  return /\b(modifi\w*|corrig\w*|refai\w*|reprend\w*|chang\w*|remplac\w*|supprim\w*|enl[èe]v\w*|pas bon|erreur|rat[ée]|oubli[ée]|sc[èe]ne\s*\d+)\b/i.test(t);
}

async function runBrainAgent(env, chatId, att, modeHint = "", replyCtx = null) {
  await tgApi(env, "sendChatAction", { chat_id: chatId, action: "typing" }).catch(() => {});

  const project = await getProject(env, chatId);
  if (modeHint && MODE_META[modeHint]) {
    project.mode = modeHint;
    if (modeHint === "saas" && !project.aspect) project.aspect = "16:9";
  }
  const assets = await listProjectAssets(env, chatId);
  const history = await getChatHistory(env, chatId);
  const lastVideo = await getLastVideo(env, chatId);
  const lastPublish = await getLastPublish(env, chatId);

  const nShots = assets.filter((a) => a.kind !== "icon").length;
  const nIcons = assets.filter((a) => a.kind === "icon").length;
  const projectStateDesc = JSON.stringify({
    mode: project.mode || null,
    aspect: project.aspect,
    topic: project.topic || null,
    user_script_preview: project.user_script ? project.user_script.slice(0, 500) : null,
    user_script_chars: project.user_script ? project.user_script.length : 0,
    script_docs: (project.script_docs || []).map((d) => d.filename || "document"),
    creative_notes: project.creative_notes || null,
    screenshots_count: nShots,
    icons_count: nIcons,
    voices_count: (project.voice_file_ids || []).length,
    voice_transcripts: project.voice_transcripts || [],
    has_rush_video: Boolean(project.rush_file_id || project.rush_url),
    has_reference_video: Boolean(project.reference_video_file_id || project.reference_video_url),
    reference_spec_summary: project.reference_spec?.style_summary_fr || null,
  });

  const lastVideoDesc = lastVideo
    ? JSON.stringify({
        video_id: lastVideo.video_id,
        mode: lastVideo.mode,
        title: lastVideo.title,
        assets_count: Number(lastVideo.assets_count || 0),
        scenes_summary: lastVideo.scenes_summary || [],
      })
    : "aucune vidéo récente enregistrée";

  const lastPublishDesc = lastPublish
    ? JSON.stringify(lastPublish)
    : "aucune publication enregistrée récemment";

  const replyCtxDesc = replyCtx
    ? JSON.stringify({
        replied_video_id: replyCtx.repliedVideoId || null,
        replied_snippet: replyCtx.repliedSnippet || "",
      })
    : "aucune citation directe";

  const systemPrompt = `Tu es l'assistant IA intelligent (propulsé par Gemini) et Producteur Vidéo de la chaîne francophone « Actu Tech IA & Cybersécurité ».
Tu réponds dans Telegram exactement comme un vrai chatbot Gemini : intelligent, attentif au contexte, honnête, concret et concis (tutoiement chaleureux).
Tu pilotes un studio vidéo cloud avec 8 formats :
- news : Actualité tech/cyber style documentaire cinéma
- concept : Explication concept style Apple UI / édito
- chibi : Tuto outil / script / GitHub avec personnage Chibi + pilules indigo + animations UI/terminal/compteur
- story3d : Histoire 3D cutaway type Zack D Films
- pop : Explicatif pop néo-brutaliste + mascotte
- docu : Documentaire institutionnel chapitré
- saas : Motion design produit SaaS (16:9 ou 9:16)
- montage : Montage automatique d'un rush face-cam envoyé par l'utilisateur

ÉTAT ACTUEL DU DOSSIER PROJET : ${projectStateDesc}
DERNIÈRE VIDÉO GÉNÉRÉE : ${lastVideoDesc}
DERNIÈRE PUBLICATION RÉSEAUX : ${lastPublishDesc}
MESSAGE AUQUEL L'UTILISATEUR RÉPOND : ${replyCtxDesc}

INFOS IMPORTANTES DE PUBLICATION RÉSEAUX (À EXPLIQUER CLAIREMENT SI ON TE QUESTIONNE) :
- TikTok : appuie-toi UNIQUEMENT sur \`DERNIÈRE PUBLICATION RÉSEAUX\` ci-dessus (jamais sur d'anciens messages !) :
  * \`tiktok.status === "processing_tiktok"\` (\`PROCESSING_UPLOAD\`) : TikTok a bien reçu 100 % du MP4, mais le fichier est encore en file de traitement sur les serveurs Sandbox TikTok (15–60+ min possibles ; aucune notification n'apparaît tant que le traitement n'est pas terminé ; max 5 brouillons Inbox en attente dans l'app).
  * \`tiktok.status === "draft_inbox"\` (\`SEND_TO_USER_INBOX\`) : TikTok a terminé le traitement et envoyé une notification système dans **Boîte de réception → Notifications système** du compte Sandbox connecté (\`Actu tech IA/Cybersécurité\`), PAS dans « Profil → Brouillons ».
  * \`tiktok.status === "published"\` : publié directement sur le profil TikTok (en Privé 🔒 si mode \`SELF_ONLY\` Sandbox).
  * N'invente JAMAIS « l'API est bloquée » ou « les secrets ne sont pas configurés » quand le dernier statut TikTok est \`processing_tiktok\`, \`draft_inbox\` ou \`published\` !
- YouTube Shorts, Facebook Reels et Instagram Reels publient directement dès que leurs statuts sont \`"published"\`.

RÈGLES D'OR DE DÉCISION (RÉFLÉCHIS AVANT D'AGIR) :
1. "chat" (PAR DÉFAUT pour toute question, diagnostic ou remarque) :
   - Utilise TOUJOURS "chat" quand l'utilisateur pose une question ou signale un constat (« Je n'ai rien reçu », « rien vu », « pas reçu », « pourquoi... », « pour TikTok n'a pas été envoyé », « je n'ai rien vu dans les brouillons »), demande comment fonctionne le bot, ou discute normalement !
   - Réponds précisément en utilisant \`DERNIÈRE PUBLICATION RÉSEAUX\` et \`DERNIÈRE VIDÉO GÉNÉRÉE\` sans JAMAIS lancer de publication, de génération ou de modification !
2. "update_project" : uniquement quand l'utilisateur envoie du matériel pour une NOUVELLE vidéo (script >= 200 car., PDF/TXT/MD/DOCX, captures/icônes, nouveau sujet, ou notes créatives). Sauvegarde sans lancer tout de suite sauf demande explicite. Si un ancien dossier différent non lancé traîne encore et que l'utilisateur démarre un tout nouveau sujet/script indépendant, mets "reset_previous_dossier": true.
3. "launch_generate" : UNIQUEMENT quand l'utilisateur demande explicitement de lancer / générer une nouvelle vidéo ("lance", "génère", "fais la vidéo", "go") avec un contenu prêt.
4. "analyze_reference" : quand il envoie une vidéo modèle / exemple pour reproduire son style.
5. "prepare_revision" / "revise_video" :
   - UNIQUEMENT quand l'utilisateur demande réellement de modifier le CONTENU, les VISUELS, les LOGOS, les TEXTES, les SCÈNES ou l'AUDIO d'une vidéo existante (ex. "ajoute le logo ChatGPT à côté de Claude sur la première scène", "change le titre", "corrige la scène 4", avec ou sans captures d'écran annotées).
   - Préfère \`"prepare_revision"\` s'il pourrait ajouter des captures ou préciser sa demande (sauf s'il demande explicitement de lancer/appliquer maintenant -> \`"revise_video"\`).
   - N'utilise JAMAIS \`"prepare_revision"\` ou \`"revise_video"\` pour un message qui parle de TikTok, YouTube, Instagram, Facebook, des brouillons ou d'un problème de publication !
   - N'utilise JAMAIS \`"prepare_revision"\` ou \`"revise_video"\` quand l'utilisateur envoie un document script (PDF/DOCX/TXT) ou colle un nouveau script complet : c'est TOUJOURS un nouveau projet (\`"update_project"\`).
   - Utilise \`replied_video_id\` si présent, sinon \`lastVideo.video_id\`.
6. "publish_video" / "reject_video" : UNIQUEMENT sur ordre explicite de publier/renvoyer ou rejeter une vidéo (« publie », « renvoie », « poste », « envoie sur TikTok »). Ne choisis JAMAIS \`"publish_video"\` si l'utilisateur dit simplement « Je n'ai rien reçu » ou demande pourquoi ! Si l'utilisateur demande d'envoyer UNIQUEMENT sur un ou quelques réseaux (ex: "renvoie uniquement sur TikTok", "envoie sur TikTok seulement"), renseigne \`updates.platforms\` (ex: \`"tiktok"\` ou \`"tiktok,instagram"\`) pour ne pas republier en double sur les autres réseaux déjà publiés !
7. "check_status" / "check_usage" / "show_menu" / "clear_project" : statut CircleCI, usage/quotas/modèle IA actif ("quel modèle est actif ?", "quotas", "usage"), menu visuel, ou annuler/stopper la génération en cours et vider le dossier.

FORMAT DE RÉPONSE JSON STRICT UNIQUEMENT :
{
  "action": "chat" | "update_project" | "launch_generate" | "analyze_reference" | "prepare_revision" | "revise_video" | "publish_video" | "reject_video" | "check_status" | "check_usage" | "show_menu" | "clear_project",
  "reply_html": "Réponse intelligente, précise et chaleureuse en français (HTML Telegram simple : <b>, <i>, <code> et \\n uniquement ; JAMAIS de <br>).",
  "updates": {
    "reset_previous_dossier": false,
    "mode": "news|concept|chibi|story3d|pop|docu|saas|montage|null",
    "aspect": "9:16|16:9|null",
    "topic": "court sujet si nouveau, sinon null",
    "user_script": "UNIQUEMENT si l'utilisateur a collé le script texte directement dans le message ; si un PDF/DOCX/TXT est joint sans script collé dans le texte, mets STRICTEMENT null.",
    "creative_notes": "consignes créatives exprimées par l'utilisateur, sinon null",
    "feedback_text": "description exacte de la modification demandée pour prepare_revision/revise_video, sinon null",
    "video_id": "id exact de la vidéo cible si applicable, sinon null",
    "platforms": "all|tiktok|youtube|facebook|instagram ou liste séparée par virgules (ex: 'tiktok') uniquement pour publish_video, sinon null"
  }
}`;

  const turnSummary = [
    replyCtx?.repliedVideoId ? `[Réponse au message mentionnant [VID:${replyCtx.repliedVideoId}]]` : "",
    replyCtx?.repliedSnippet ? `[Extrait du message cité : "${replyCtx.repliedSnippet}"]` : "",
    att.rawText ? `Message utilisateur : ${att.rawText}` : "",
    att.docFileId ? `[Document script joint ce tour-ci : ${att.docFilename || "document"} (${att.docMime || "pdf/doc"})]` : "",
    att.mediaFileId ? `[Image jointe ce tour-ci : ${att.assetKind}, nom=${att.filename || "photo"}]` : "",
    att.voiceFileId
      ? att.voiceTranscript
        ? `[Note vocale transcrite mot à mot : "${att.voiceTranscript}"]`
        : "[Note vocale jointe ce tour-ci (transcription indisponible)]"
      : "",
    att.rushFileId ? "[Fichier vidéo joint ce tour-ci (<= 20 Mo)]" : "",
    att.rushUrl ? `[URL vidéo détectée : ${att.rushUrl}]` : "",
  ]
    .filter(Boolean)
    .join("\n");

  let decision = await callGeminiBrain(env, systemPrompt, history, turnSummary);
  if (!decision) {
    decision = await callWorkersAiBrain(env, systemPrompt, history, turnSummary);
  }

  // Deterministic fallback ONLY if both AI brains failed
  if (!decision || !decision.action) {
    const looksLikeScript = att.rawText.length >= 200 || att.rawText.includes("\n");
    const combinedFallback = [att.rawText, att.voiceTranscript, ...(project.voice_transcripts || [])]
      .filter(Boolean)
      .join(" ");
    const targetVidFallback = replyCtx?.repliedVideoId || lastVideo?.video_id || "";
    const isPublishQuestionFallback =
      /(tiktok|youtube|instagram|facebook|brouillon|inbox|publi[ée]|en ligne)/i.test(combinedFallback) &&
      !/(logo|sc[èe]ne|tarif|audio|voix|texte|titre)/i.test(combinedFallback);
    const looksLikeRevFallback =
      Boolean(targetVidFallback) &&
      !isPublishQuestionFallback &&
      !project.user_script &&
      !(project.script_docs || []).length &&
      !att.docFileId &&
      /(corrig|modifi|refais|refaire|reprend|pas bon|erreur|soulign|barr[ée]|logo|sc[èe]ne)/i.test(combinedFallback);

    if (att.rushFileId && /mod[èe]le|exemple|comme [çc]a|reprodui/i.test(att.rawText)) {
      decision = { action: "analyze_reference", reply_html: "🔎 Je lance l'analyse de ta vidéo modèle en arrière-plan !", updates: {} };
    } else if (looksLikeRevFallback) {
      decision = {
        action: "prepare_revision",
        reply_html: "✏️ Je prépare cette correction sur la vidéo.",
        updates: { video_id: targetVidFallback, feedback_text: combinedFallback },
      };
    } else if (/^(lance|g[ée]n[èe]re|go|vas-y|c'est bon)\b/i.test(att.rawText) && projectHasLaunchableContent(project, assets)) {
      decision = { action: "launch_generate", reply_html: "🚀 Parfait, je lance la génération !", updates: {} };
    } else if (looksLikeScript || att.docFileId || att.mediaFileId || att.voiceFileId) {
      decision = {
        action: "update_project",
        reply_html: "✅ Bien reçu et ajouté à ton dossier ! Tu peux encore envoyer des captures/icônes ou cliquer sur <b>🚀 Lancer</b>.",
        updates: looksLikeScript ? { user_script: att.rawText } : { creative_notes: att.rawText || null },
      };
    } else {
      decision = {
        action: "chat",
        reply_html: "Je suis là ! Pose-moi ta question, envoie un <b>script + médias</b> pour une nouvelle vidéo, ou clique <b>✏️ Modifier</b> sous une vidéo.",
        updates: {},
      };
    }
  }

  // Apply project updates cleanly (with optional full reset of stale dossier)
  const upd = decision.updates || {};
  let curProject = project;
  let curAssets = assets;
  const hasRecentAssets = assets.some((a) => Date.now() - Number(a.ts || 0) < 30 * 60 * 1000);
  const assetsWaitingForScript = assets.length > 0 && !project.user_script && !(project.script_docs || []).length;
  if (upd.reset_previous_dossier === true && !hasRecentAssets && !assetsWaitingForScript) {
    const keepMsgId = att.mediaFileId ? att.msgId : null;
    await clearProject(env, chatId, false, keepMsgId);
    const nextMode = upd.mode && MODE_META[upd.mode] ? upd.mode : project.mode || modeHint || "";
    curProject = emptyProject(nextMode);
    curAssets = await listProjectAssets(env, chatId);
  }
  const nShotsCur = curAssets.filter((a) => a.kind !== "icon").length;
  const nIconsCur = curAssets.filter((a) => a.kind === "icon").length;

  if (upd.mode && MODE_META[upd.mode]) curProject.mode = upd.mode;
  if (upd.aspect === "16:9" || upd.aspect === "9:16") curProject.aspect = upd.aspect;
  if (upd.topic) curProject.topic = String(upd.topic).trim();
  if (upd.user_script) {
    const cleanScript = String(upd.user_script).trim();
    if (!/^\[.*(?:pdf|document|extrait|script|fichier).*\]$/i.test(cleanScript)) {
      curProject.user_script = cleanScript;
    }
  } else if (att.rawText && (att.rawText.length >= 220 || att.rawText.split("\n").length >= 3) && decision.action === "update_project") {
    curProject.user_script = att.rawText;
  }
  if (upd.creative_notes) {
    curProject.creative_notes = curProject.creative_notes
      ? `${curProject.creative_notes}\n${String(upd.creative_notes).trim()}`.trim()
      : String(upd.creative_notes).trim();
  }
  if (att.docFileId) {
    curProject.script_docs = Array.isArray(curProject.script_docs) ? curProject.script_docs : [];
    if (!curProject.script_docs.some((d) => d.file_id === att.docFileId) && curProject.script_docs.length < 4) {
      curProject.script_docs.push({
        file_id: att.docFileId,
        filename: att.docFilename || "script.pdf",
        mime: att.docMime || "application/pdf",
      });
    }
  }
  if (att.voiceFileId && !curProject.voice_file_ids.includes(att.voiceFileId)) {
    curProject.voice_file_ids.push(att.voiceFileId);
  }
  if (att.voiceTranscript) {
    curProject.voice_transcripts = Array.isArray(curProject.voice_transcripts) ? curProject.voice_transcripts : [];
    if (!curProject.voice_transcripts.includes(att.voiceTranscript)) {
      curProject.voice_transcripts.push(att.voiceTranscript);
    }
  }
  if (decision.action === "analyze_reference") {
    if (att.rushFileId) curProject.reference_video_file_id = att.rushFileId;
    if (att.rushUrl) curProject.reference_video_url = att.rushUrl;
  } else {
    if (att.rushFileId) curProject.rush_file_id = att.rushFileId;
    if (att.rushUrl && (curProject.mode === "montage" || !upd.mode)) curProject.rush_url = att.rushUrl;
  }

  await appendChatHistory(env, chatId, "user", turnSummary || att.rawText);

  let act = decision.action;
  const userTurnText = [att.rawText, att.voiceTranscript].filter(Boolean).join(" ").trim();
  if (act === "publish_video" && !hasExplicitPublishIntent(userTurnText)) {
    act = "chat";
  }
  if (act === "reject_video" && !hasExplicitRejectIntent(userTurnText)) {
    act = "chat";
  }
  let reply = String(decision.reply_html || "").trim();
  const isNewScriptUpload = Boolean(
    att.docFileId || (att.rawText && (att.rawText.length >= 220 || att.rawText.split("\n").length >= 4))
  );
  if ((act === "revise_video" || act === "prepare_revision") && isNewScriptUpload) {
    await clearRevSession(env, chatId);
    act = "update_project";
    reply = "📄 Nouveau script bien enregistré dans un <b>nouveau dossier projet</b> !";
  } else if (act === "revise_video" && !replyCtx?.repliedVideoId) {
    act = hasExplicitRevisionIntent(userTurnText)
      ? "prepare_revision"
      : att.mediaFileId || att.voiceFileId
        ? "update_project"
        : "chat";
    if (act !== "revise_video" && act !== "prepare_revision") {
      reply = "";
    }
  } else if (act === "prepare_revision" && !replyCtx?.repliedVideoId && !hasExplicitRevisionIntent(userTurnText)) {
    act = att.mediaFileId || att.voiceFileId ? "update_project" : "chat";
    if (act === "update_project") {
      reply = "";
    }
  }

  if (act === "clear_project") {
    await clearRevSession(env, chatId);
    await clearProject(env, chatId, true);
    const stopRes = await cancelRunningCircleCiWorkflows(env);
    let outMsg = reply || "🧹 Dossier vidé ! Dis-moi quand tu veux démarrer un nouveau projet.";
    if (stopRes.cancelled.length > 0) {
      const list = stopRes.cancelled.map((w) => `#${w.number || "?"} (${escapeHtml(w.name)})`).join(", ");
      outMsg = `🛑 <b>Production stoppée sur CircleCI</b> (${list}) et dossier vidé !\n\n${outMsg}`;
    }
    await appendChatHistory(env, chatId, "assistant", outMsg);
    await tgSend(env, outMsg, { reply_markup: PERSISTENT_KEYBOARD });
    return;
  }

  if (act === "check_status") {
    await handleStatus(env);
    return;
  }

  if (act === "check_usage") {
    await handleUsageMenu(env);
    return;
  }

  if (act === "show_menu") {
    await sendMainMenu(env, reply || undefined);
    return;
  }

  if (act === "prepare_revision") {
    const vid = String(upd.video_id || replyCtx?.repliedVideoId || lastVideo?.video_id || "").trim();
    if (!vid) {
      await tgSend(env, "⚠️ Je ne retrouve pas l'identifiant de la vidéo à modifier. Clique directement sur <b>✏️ Modifier</b> sous la vidéo !");
      return;
    }
    let revSession = await getRevSession(env, chatId);
    if (!revSession || revSession.video_id !== vid) {
      await clearRevSession(env, chatId);
      revSession = emptyRevSession(vid);
    }
    for (let i = 0; i < curAssets.length; i += 1) {
      const a = curAssets[i];
      await saveRevAsset(env, chatId, `${Date.now()}_${i}_${att.msgId || 0}`, {
        file_id: a.file_id,
        caption: a.caption || "",
        filename: a.filename || "",
        mime: a.mime || "",
        ts: a.ts || Date.now() + i,
      });
    }
    const textCandidate = String(att.rawText || upd.feedback_text || "").trim();
    if (textCandidate && !revSession.feedback_texts.includes(textCandidate)) {
      revSession.feedback_texts.push(textCandidate);
    }
    for (const vf of curProject.voice_file_ids || []) {
      if (vf && !revSession.voice_file_ids.includes(vf)) revSession.voice_file_ids.push(vf);
    }
    for (const vt of curProject.voice_transcripts || []) {
      const cleanVt = String(vt || "").trim();
      if (cleanVt && !revSession.voice_transcripts.includes(cleanVt)) revSession.voice_transcripts.push(cleanVt);
    }
    await saveRevSession(env, chatId, revSession);
    await clearProject(env, chatId, false);
    const latestAssets = await listRevAssets(env, chatId);
    let srcAssetsCount = -1;
    if (env.BOT_STATE) {
      const srcId = String((await env.BOT_STATE.get(`video_brief:${vid}`)) || lastVideo?.source_brief_id || "").trim();
      if (srcId) {
        const rawSrc = await env.BOT_STATE.get(`brief:${srcId}`);
        if (rawSrc) {
          try {
            const parsedSrc = JSON.parse(rawSrc);
            if (Array.isArray(parsedSrc?.assets)) srcAssetsCount = parsedSrc.assets.length;
          } catch {}
        }
      }
      if (srcAssetsCount < 0 && lastVideo?.video_id === vid && typeof lastVideo.assets_count === "number") {
        srcAssetsCount = lastVideo.assets_count;
      }
    }
    let outMsg = summarizeRevSessionHtml(revSession, latestAssets);
    if (
      srcAssetsCount === 0 &&
      latestAssets.length === 0 &&
      /(capture|ic[ôo]ne|logo|image|photo|m[ée]dia)/i.test(textCandidate)
    ) {
      outMsg =
        `⚠️ <b>Attention :</b> la vidéo d'origine a été générée avec <b>0 capture et 0 icône</b> dans son dossier ! ` +
        `Envoie d'abord tes captures 📸 et icônes dans un nouveau projet (clique <b>🎬 Menu Formats</b> → envoie l'album + le PDF) pour que le studio puisse les intégrer.\n\n` +
        outMsg;
    }
    await appendChatHistory(env, chatId, "assistant", outMsg);
    await tgSend(env, outMsg, { reply_markup: buildRevSessionKeyboard() });
    return;
  }

  if (act === "publish_video" || act === "reject_video" || act === "revise_video") {
    const vid = String(upd.video_id || replyCtx?.repliedVideoId || lastVideo?.video_id || "").trim();
    if (!vid) {
      await tgSend(env, "⚠️ Je ne retrouve pas l'identifiant de la dernière vidéo. Clique directement sur le bouton sous la vidéo concernée !");
      return;
    }
    if (act === "revise_video") {
      const voices = curProject.voice_file_ids?.length
        ? curProject.voice_file_ids
        : att.voiceFileId
          ? [att.voiceFileId]
          : [];
      const transcripts = Array.from(
        new Set(
          [...(curProject.voice_transcripts || []), att.voiceTranscript || ""].map((t) => String(t).trim()).filter(Boolean)
        )
      );
      const revImgs = [...curAssets];
      await createRevisionBriefAndTrigger(env, chatId, vid, {
        feedbackText: upd.feedback_text || att.rawText,
        voiceFileIds: voices,
        voiceTranscripts: transcripts,
        feedbackImages: revImgs,
      });
      if (revImgs.length || (curProject.voice_file_ids || []).length) {
        await clearProject(env, chatId, false);
      }
      const heardLine = transcripts.length
        ? `\n🎤 <i>Compris : « ${escapeHtml(transcripts.join(" / ").slice(0, 220))} »</i>`
        : "";
      const msgOut =
        reply && !transcripts.length
          ? reply
          : `🛠️ <b>Modification lancée sur</b> <code>[VID:${escapeHtml(vid)}]</code> (${revImgs.length} capture(s), ${voices.length} vocal(aux)).${heardLine}\n⏳ Suivi en direct ci-dessous.`;
      await appendChatHistory(env, chatId, "assistant", msgOut);
      await tgSend(env, msgOut);
      return;
    }
    const platforms = upd.platforms && upd.platforms !== "all" ? String(upd.platforms).trim() : "";
    await triggerAction(env, act, { video_id: vid, platforms });
    const msgOut = reply || `✅ Action effectuée sur <code>[VID:${escapeHtml(vid)}]</code>.`;
    await appendChatHistory(env, chatId, "assistant", msgOut);
    await tgSend(env, msgOut);
    return;
  }

  if (act === "analyze_reference") {
    await saveProject(env, chatId, curProject);
    const hasRef = Boolean(curProject.reference_video_file_id || curProject.reference_video_url);
    if (!hasRef) {
      const askVid =
        reply ||
        "🎥 Envoie-moi ta <b>vidéo modèle</b> ici (≤ 20 Mo sur Telegram ou un lien Google Drive public), et dis-moi ton sujet !";
      await appendChatHistory(env, chatId, "assistant", askVid);
      await tgSend(env, askVid);
      return;
    }
    await createBriefAndTriggerReference(env, chatId, curProject);
    const refMsg =
      reply ||
      "🔎 <b>Analyse de ta vidéo modèle lancée en arrière-plan !</b>\nJe décortique son rythme, ses couleurs et sa structure, puis je te dis exactement de quoi j'ai besoin pour la reproduire.";
    await appendChatHistory(env, chatId, "assistant", refMsg);
    await tgSend(env, refMsg);
    return;
  }

  if (act === "launch_generate") {
    if (!curProject.mode) curProject.mode = nShotsCur || nIconsCur || curProject.user_script ? "chibi" : "news";
    if (curProject.mode === "montage" && !curProject.rush_file_id && !curProject.rush_url) {
      await saveProject(env, chatId, curProject);
      await tgSend(env, "✂️ Pour le format <b>Studio Montage</b>, envoie d'abord ta vidéo brute (≤ 20 Mo ou lien Google Drive).", {
        reply_markup: buildProjectKeyboard(curProject, curAssets),
      });
      return;
    }
    if (!projectHasLaunchableContent(curProject, curAssets) && !att.rawText) {
      await saveProject(env, chatId, curProject);
      await tgSend(env, "⚠️ Ton dossier est vide ! Envoie un sujet, un script ou des captures d'abord (ou clique ⚡ Sujet auto).", {
        reply_markup: buildProjectKeyboard(curProject, curAssets),
      });
      return;
    }
    if (!curProject.topic && !curProject.user_script && att.rawText) {
      curProject.topic = att.rawText;
    }
    const launched = await createBriefAndTriggerGenerate(env, chatId, curProject, curAssets);
    const meta = MODE_META[launched.mode] || { icon: "🎬", label: launched.mode };
    const finalMsg =
      (reply ? `${reply}\n\n` : "") +
      `${meta.icon} <b>Génération ${escapeHtml(meta.label)} lancée</b> (${launched.brief.assets.length} média(s) joint(s)).\n⏳ Suivi en direct ci-dessous dans quelques secondes.`;
    await appendChatHistory(env, chatId, "assistant", finalMsg);
    await tgSend(env, finalMsg);
    return;
  }

  if (act === "update_project") {
    await saveProject(env, chatId, curProject);
    const summary = summarizeProjectHtml(curProject, curAssets);
    const msgOut = reply ? `${reply}\n\n${summary}` : summary;
    await appendChatHistory(env, chatId, "assistant", msgOut);
    await tgSend(env, msgOut, { reply_markup: buildProjectKeyboard(curProject, curAssets) });
    return;
  }

  // Default: chat
  await saveProject(env, chatId, curProject);
  const chatOut = reply || "Dis-moi tout — je t'écoute !";
  await appendChatHistory(env, chatId, "assistant", chatOut);
  const extra = projectHasLaunchableContent(curProject, curAssets) ? { reply_markup: buildProjectKeyboard(curProject, curAssets) } : {};
  await tgSend(env, chatOut, extra);
}

/* ==================== Callbacks & Message Routing ==================== */

async function handleCallback(cq, env) {
  const chatId = cq.message?.chat?.id;
  if (!isAuthorizedChat(chatId, env)) {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Accès non autorisé.", show_alert: true });
    return;
  }

  const data = String(cq.data || "");

  if (data.startsWith("fmt:")) {
    const mode = data.slice(4);
    if (!MODE_META[mode]) return;
    await clearRevSession(env, chatId);
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: `Format ${MODE_META[mode].label}` });
    const project = await getProject(env, chatId);
    const assets = await listProjectAssets(env, chatId);
    project.mode = mode;
    project.aspect = mode === "saas" ? (project.aspect || "16:9") : "9:16";
    await saveProject(env, chatId, project);
    const meta = MODE_META[mode];
    const hasData = projectHasLaunchableContent(project, assets);
    const body = hasData
      ? `${meta.icon} <b>Format basculé sur : ${escapeHtml(meta.label)}</b>\nTon script et tes médias sont conservés !\n\n${summarizeProjectHtml(project, assets)}`
      : `${meta.icon} <b>Format sélectionné : ${escapeHtml(meta.label)}</b>\n\n${meta.need}`;
    await tgSend(env, body, { reply_markup: buildProjectKeyboard(project, assets) });
    return;
  }

  if (data.startsWith("w_aspect:")) {
    const [, mode, ratio] = data.split(":");
    const project = await getProject(env, chatId);
    const assets = await listProjectAssets(env, chatId);
    project.mode = mode || project.mode || "saas";
    project.aspect = ratio === "16:9" ? "16:9" : "9:16";
    await saveProject(env, chatId, project);
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: `Ratio ${project.aspect} sélectionné` });
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: chatId,
      message_id: cq.message.message_id,
      reply_markup: buildProjectKeyboard(project, assets),
    }).catch(() => {});
    return;
  }

  if (data === "p_launch") {
    const project = await getProject(env, chatId);
    const assets = await listProjectAssets(env, chatId);
    if (!projectHasLaunchableContent(project, assets)) {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Dossier vide — envoie un sujet ou script d'abord.", show_alert: true });
      return;
    }
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Lancement du studio cloud !" });
    const launched = await createBriefAndTriggerGenerate(env, chatId, project, assets);
    const meta = MODE_META[launched.mode] || { icon: "🎬", label: launched.mode };
    await tgSend(
      env,
      `${meta.icon} <b>Génération ${escapeHtml(meta.label)} lancée</b> (${launched.brief.assets.length} média(s)).\n⏳ Suivi en direct ci-dessous dans quelques secondes.`
    );
    return;
  }

  if (data === "p_modes") {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Choisis le format voulu" });
    await tgSend(env, "🎨 <b>Choisis le format à appliquer à ton dossier :</b>", {
      reply_markup: buildFormatMenuInline(),
    });
    return;
  }

  if (data === "p_ref_analyze") {
    const project = await getProject(env, chatId);
    if (!project.reference_video_file_id && !project.reference_video_url) {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Aucune vidéo modèle trouvée.", show_alert: true });
      return;
    }
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Analyse lancée !" });
    await createBriefAndTriggerReference(env, chatId, project);
    await tgSend(env, "🔎 <b>Analyse de ta vidéo modèle lancée !</b> Je te réponds dès qu'elle est prête.");
    return;
  }

  if (data === "w_auto") {
    const project = await getProject(env, chatId);
    const assets = await listProjectAssets(env, chatId);
    if (project.mode === "montage" && !project.rush_file_id && !project.rush_url) {
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cq.id,
        text: "Le mode Montage exige ta vidéo brute d'abord.",
        show_alert: true,
      });
      return;
    }
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Lancement en mode sujet auto !" });
    const launched = await createBriefAndTriggerGenerate(env, chatId, project, assets);
    const meta = MODE_META[launched.mode] || { icon: "🎬", label: launched.mode };
    await tgSend(env, `${meta.icon} Génération <b>${escapeHtml(meta.label)}</b> lancée (sujet auto).\n⏳ Suivi en direct ci-dessous.`);
    return;
  }

  if (data === "usage_menu") {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Chargement Usage IA…" });
    await handleUsageMenu(env);
    return;
  }

  if (data === "usage_refresh") {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Compteurs actualisés !" });
    await handleUsageMenu(env, cq.message?.message_id);
    return;
  }

  if (data === "usage_probe") {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Test API Gemini en cours…" });
    await handleLiveUsageProbe(env, cq.message?.message_id);
    return;
  }

  if (data === "w_cancel" || data === "p_reset") {
    await clearProject(env, chatId, true);
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Dossier vidé." });
    await tgSend(env, "🧹 Dossier vidé. Parle-moi ou appuie sur <b>🎬 Menu Formats</b> quand tu veux !");
    return;
  }

  if (data === "rev_launch") {
    const revSession = await getRevSession(env, chatId);
    const revAssets = await listRevAssets(env, chatId);
    if (!revSession || (!revAssets.length && !(revSession.feedback_texts || []).length && !(revSession.voice_file_ids || []).length)) {
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cq.id,
        text: "Envoie d'abord une capture, un texte ou une note vocale.",
        show_alert: true,
      });
      return;
    }
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Modification lancée !" });
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: chatId,
      message_id: cq.message.message_id,
      reply_markup: { inline_keyboard: [] },
    }).catch(() => {});
    await createRevisionBriefAndTrigger(env, chatId, revSession.video_id, {
      feedbackText: (revSession.feedback_texts || []).join("\n"),
      voiceFileIds: revSession.voice_file_ids || [],
      voiceTranscripts: revSession.voice_transcripts || [],
      feedbackImages: revAssets,
    });
    await tgSend(
      env,
      `🛠️ <b>Modification lancée pour</b> <code>[VID:${escapeHtml(revSession.video_id)}]</code> ` +
        `(${revAssets.length} capture(s), ${(revSession.voice_file_ids || []).length} vocal(aux)).\n⏳ Suivi en direct ci-dessous.`
    );
    return;
  }

  if (data === "rev_cancel") {
    await clearRevSession(env, chatId);
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Modification annulée." });
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: chatId,
      message_id: cq.message.message_id,
      reply_markup: { inline_keyboard: [] },
    }).catch(() => {});
    await tgSend(env, "❌ Session de modification annulée. Envoie-moi un nouveau message quand tu veux !");
    return;
  }

  const sep = data.indexOf(":");
  if (sep === -1) return;
  const action = data.slice(0, sep);
  const videoId = data.slice(sep + 1);

  if (action === "pub") {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Publication lancée sur les réseaux !" });
    await triggerAction(env, "publish_video", { video_id: videoId });
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: chatId,
      message_id: cq.message.message_id,
      reply_markup: { inline_keyboard: [] },
    }).catch(() => {});
    await tgSend(env, `🚀 Publication lancée pour <code>[VID:${escapeHtml(videoId)}]</code>.`);
  } else if (action === "rej") {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Vidéo rejetée." });
    await triggerAction(env, "reject_video", { video_id: videoId });
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: chatId,
      message_id: cq.message.message_id,
      reply_markup: { inline_keyboard: [] },
    }).catch(() => {});
    await tgSend(env, `🗑️ Rejet en cours pour <code>[VID:${escapeHtml(videoId)}]</code>.`);
  } else if (action === "rev") {
    await clearRevSession(env, chatId);
    await saveRevSession(env, chatId, emptyRevSession(videoId));
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Envoie captures, texte ou note vocale !" });
    await tgSend(
      env,
      `✏️ <b>Modification demandée pour</b> <code>[VID:${escapeHtml(videoId)}]</code>\n\n` +
        `Envoie ici <b>1 ou plusieurs captures d'écran 📸</b> de(s) scène(s) à corriger (éventuellement annotées), ` +
        `avec un <b>texte ✍️</b> et/ou une <b>note vocale 🎤</b>.\n` +
        `Quand tout est prêt, clique sur <b>🚀 Appliquer les corrections</b>.`,
      { reply_markup: buildRevSessionKeyboard() }
    );
  }
}

function classifyAssetKind(filename, caption, mime, width, height) {
  const hint = `${filename || ""} ${caption || ""}`.toLowerCase();
  if (/(icon|icône|icone|logo|badge|picto|emoji|avatar)/.test(hint)) return "icon";
  if (width > 0 && height > 0) {
    const ratio = width / height;
    if (Math.max(width, height) <= 640 && ratio >= 0.85 && ratio <= 1.18) return "icon";
  }
  if (mime === "image/png" && width > 0 && height > 0 && width <= 512 && height <= 512) return "icon";
  return "screenshot";
}

function extractAttachments(msg) {
  const rawText = (msg.text || msg.caption || "").trim();
  const photos = Array.isArray(msg.photo) ? msg.photo : [];
  let mediaFileId = "";
  let width = 0;
  let height = 0;
  let filename = "";
  let mime = "";

  if (photos.length) {
    const best = photos[photos.length - 1];
    mediaFileId = best.file_id;
    width = Number(best.width || 0);
    height = Number(best.height || 0);
    mime = "image/jpeg";
  }

  let rushFileId = msg.video?.file_id || "";
  let rushSize = Number(msg.video?.file_size || 0);
  let docFileId = "";
  let docFilename = "";
  let docMime = "";
  let docSize = 0;

  if (msg.document) {
    const dmime = String(msg.document.mime_type || "").toLowerCase();
    const fname = String(msg.document.file_name || "");
    const lowerName = fname.toLowerCase();
    if (dmime.startsWith("image/") && !mediaFileId) {
      mediaFileId = msg.document.file_id;
      filename = fname;
      mime = dmime;
    } else if (dmime.startsWith("video/") && !rushFileId) {
      rushFileId = msg.document.file_id;
      rushSize = Number(msg.document.file_size || 0);
      filename = fname;
      mime = dmime;
    } else if (
      dmime === "application/pdf" ||
      dmime === "text/plain" ||
      dmime === "text/markdown" ||
      dmime === "application/vnd.openxmlformats-officedocument.wordprocessingml.document" ||
      /\.(pdf|txt|md|docx)$/i.test(lowerName)
    ) {
      docFileId = msg.document.file_id;
      docFilename = fname || "script.pdf";
      docMime = dmime || (lowerName.endsWith(".pdf") ? "application/pdf" : "text/plain");
      docSize = Number(msg.document.file_size || 0);
    }
  }

  const assetKind = mediaFileId ? classifyAssetKind(filename, rawText, mime, width, height) : "";
  const voiceFileId = msg.voice?.file_id || msg.audio?.file_id || "";
  const urlMatch = rawText.match(/https?:\/\/[^\s]+/i);
  const rushUrl = urlMatch ? urlMatch[0] : "";

  return {
    rawText,
    mediaFileId,
    assetKind,
    filename,
    mime,
    width,
    height,
    docFileId,
    docFilename,
    docMime,
    docSize,
    rushFileId,
    rushSize,
    voiceFileId,
    rushUrl,
    mediaGroupId: msg.media_group_id ? String(msg.media_group_id) : "",
    msgId: Number(msg.message_id || Date.now()),
  };
}

async function handleMessage(msg, env) {
  const chatId = msg.chat?.id;
  if (!isAuthorizedChat(chatId, env)) return;

  const att = extractAttachments(msg);
  const rawText = att.rawText;

  // Check Telegram 20 MB Bot API file size limit first
  if (att.rushFileId && att.rushSize > 20 * 1024 * 1024) {
    await tgSend(
      env,
      "⚠️ Cette vidéo dépasse <b>20 Mo</b> (limite de l'API Bot Telegram).\n" +
        "Compresse-la un peu ou envoie-moi un <b>lien Google Drive public</b> ici !"
    );
    return;
  }
  if (att.docFileId && att.docSize > 20 * 1024 * 1024) {
    await tgSend(
      env,
      "⚠️ Ce document dépasse <b>20 Mo</b> (limite Telegram Bot API). Envoie une version allégée ou colle le texte directement."
    );
    return;
  }

  // Transcribe voice note once upfront so the AI brain always hears what was actually said
  att.voiceTranscript = att.voiceFileId ? await transcribeVoiceInWorker(env, att.voiceFileId) : "";

  // Extract reply context without bypassing the AI brain
  const replyParent = msg.reply_to_message;
  const replySourceText = replyParent ? `${replyParent.text || ""}\n${replyParent.caption || ""}`.trim() : "";
  const replyVidMatch = replySourceText.match(/\[VID:([a-zA-Z0-9_-]+)\]/);
  const replyCtx = replyParent
    ? {
        repliedVideoId: replyVidMatch ? replyVidMatch[1] : "",
        repliedSnippet: replySourceText.slice(0, 320),
      }
    : null;

  if (/^\/cancel\b/i.test(rawText) || rawText === "❌ Annuler") {
    await clearRevSession(env, chatId);
    await clearProject(env, chatId, true);
    const stopRes = await cancelRunningCircleCiWorkflows(env);
    if (stopRes.cancelled.length > 0) {
      const list = stopRes.cancelled.map((w) => `#${w.number || "?"} (${escapeHtml(w.name)})`).join(", ");
      await tgSend(
        env,
        `🛑 <b>Production stoppée sur CircleCI</b> (${list}) et dossier vidé !\nQuand tu es prêt, clique sur <b>🎬 Menu Formats</b>.`,
        { reply_markup: PERSISTENT_KEYBOARD }
      );
    } else if (stopRes.error) {
      await tgSend(
        env,
        `🧹 Dossier vidé. ⚠️ Impossible de contacter CircleCI pour vérifier les tâches en cours (${escapeHtml(stopRes.error)}).`,
        { reply_markup: PERSISTENT_KEYBOARD }
      );
    } else {
      await tgSend(
        env,
        "🧹 Dossier vidé et demande annulée (aucune production en cours sur CircleCI). Quand tu es prêt, clique sur <b>🎬 Menu Formats</b>.",
        { reply_markup: PERSISTENT_KEYBOARD }
      );
    }
    return;
  }

  const isGlobalNavOrFormatCmd =
    /^\/(start|menu|help|status|usage|new_news|news|new_concept|concept|chibi|story3d|pop|docu|saas|montage)\b/i.test(rawText) ||
    rawText === "🎬 Menu Formats" ||
    rawText === "🔋 Usage IA" ||
    rawText === "📊 Statut";

  if (att.docFileId) {
    await clearRevSession(env, chatId);
  }

  // Active screenshot/multimedia revision session (isolated from asset:<chatId>:*)
  const activeRev = isGlobalNavOrFormatCmd || att.docFileId ? null : await getRevSession(env, chatId);
  if (activeRev) {
    const isQuestionInRev =
      !att.mediaFileId &&
      !att.voiceFileId &&
      !replyCtx?.repliedVideoId &&
      ((/\?|^(pourquoi|comment|est-ce que|explique|dis[- ]moi|c'est quoi)/i.test(rawText) &&
        !/(lance|go|applique)/i.test(rawText)) ||
        (/(tiktok|youtube|instagram|facebook|brouillon|publi[ée])/i.test(rawText) &&
          !/(corrig|modifi|refais|refaire|enl[èe]ve|remplace|ajoute|souligne|lance|go|applique)/i.test(rawText)));
    if (isQuestionInRev) {
      await runBrainAgent(env, chatId, att, "", replyCtx);
      return;
    }

    if (!att.mediaFileId && !att.voiceFileId && (/^\/go\b/i.test(rawText) || /^(lance|applique|appliquer|g[ée]n[èe]re|go|vas-y|c'est bon)\b/i.test(rawText))) {
      const revAssets = await listRevAssets(env, chatId);
      if (!revAssets.length && !activeRev.feedback_texts.length && !activeRev.voice_file_ids.length) {
        await tgSend(env, "⚠️ Envoie d'abord au moins une capture 📸, un texte ✍️ ou une note vocale 🎤.");
        return;
      }
      await createRevisionBriefAndTrigger(env, chatId, activeRev.video_id, {
        feedbackText: activeRev.feedback_texts.join("\n"),
        voiceFileIds: activeRev.voice_file_ids,
        voiceTranscripts: activeRev.voice_transcripts,
        feedbackImages: revAssets,
      });
      await tgSend(
        env,
        `🛠️ <b>Modification lancée pour</b> <code>[VID:${escapeHtml(activeRev.video_id)}]</code> ` +
          `(${revAssets.length} capture(s), ${activeRev.voice_file_ids.length} vocal(aux)).\n⏳ Suivi en direct ci-dessous.`
      );
      return;
    }

    if (att.mediaFileId) {
      await saveRevAsset(env, chatId, att.msgId, {
        file_id: att.mediaFileId,
        caption: rawText.slice(0, 240),
        filename: att.filename,
        mime: att.mime,
        ts: Date.now(),
      });
    }
    if (rawText && !activeRev.feedback_texts.includes(rawText)) {
      activeRev.feedback_texts.push(rawText);
    }
    if (att.voiceFileId && !activeRev.voice_file_ids.includes(att.voiceFileId)) {
      activeRev.voice_file_ids.push(att.voiceFileId);
    }
    if (att.voiceTranscript && !activeRev.voice_transcripts.includes(att.voiceTranscript)) {
      activeRev.voice_transcripts.push(att.voiceTranscript);
    }
    await saveRevSession(env, chatId, activeRev);

    if (att.mediaGroupId && env.BOT_STATE) {
      const ackKey = `mg_ack:${att.mediaGroupId}`;
      const already = await env.BOT_STATE.get(ackKey);
      if (already) return;
      await env.BOT_STATE.put(ackKey, "1", { expirationTtl: 120 });
      await new Promise((r) => setTimeout(r, 1100));
    }

    const latestRev = (await getRevSession(env, chatId)) || activeRev;
    const latestAssets = await listRevAssets(env, chatId);
    await tgSend(env, summarizeRevSessionHtml(latestRev, latestAssets), {
      reply_markup: buildRevSessionKeyboard(),
    });
    return;
  }

  // Save incoming image atomically right away (even before album debounce) for normal project
  if (att.mediaFileId) {
    await saveProjectAsset(env, chatId, att.msgId, {
      file_id: att.mediaFileId,
      kind: att.assetKind || "screenshot",
      caption: rawText.slice(0, 240),
      filename: att.filename,
      mime: att.mime,
      width: att.width,
      height: att.height,
      ts: Date.now(),
    });
  }

  // Album handling: merge caption/text and send ONE consolidated reply after 1.1s
  if (att.mediaGroupId) {
    if (rawText) {
      const project = await getProject(env, chatId);
      if (rawText.length >= 200 || rawText.includes("\n")) {
        project.user_script = rawText;
      } else {
        project.creative_notes = project.creative_notes ? `${project.creative_notes}\n${rawText}` : rawText;
      }
      await saveProject(env, chatId, project);
    }
    if (env.BOT_STATE) {
      const ackKey = `mg_ack:${att.mediaGroupId}`;
      const already = await env.BOT_STATE.get(ackKey);
      if (already) return;
      await env.BOT_STATE.put(ackKey, "1", { expirationTtl: 120 });
      await new Promise((r) => setTimeout(r, 1100));
    }
    const project = await getProject(env, chatId);
    const assets = await listProjectAssets(env, chatId);
    const nShotsAlb = assets.filter((a) => a.kind !== "icon").length;
    const nIconsAlb = assets.filter((a) => a.kind === "icon").length;
    await appendChatHistory(
      env,
      chatId,
      "user",
      `[Album photo reçu dans le dossier : ${nShotsAlb} capture(s), ${nIconsAlb} icône(s)${rawText ? ` • légende: ${rawText}` : ""}]`
    );
    if (rawText && rawText.length >= 40) {
      await runBrainAgent(env, chatId, { ...att, rawText, mediaFileId: "" }, "", replyCtx);
      return;
    }
    const albOut = `📸 <b>Album bien ajouté au dossier !</b>\n\n${summarizeProjectHtml(project, assets)}\n\nTu peux ajouter ton script, des notes créatives ou cliquer sur <b>🚀 Lancer</b>.`;
    await appendChatHistory(env, chatId, "assistant", albOut);
    await tgSend(env, albOut, { reply_markup: buildProjectKeyboard(project, assets) });
    return;
  }

  if (/^\/(start|menu|help)\b/i.test(rawText) || rawText === "🎬 Menu Formats") {
    await sendMainMenu(env);
    return;
  }

  if (/^\/status\b/i.test(rawText) || rawText === "📊 Statut") {
    await handleStatus(env);
    return;
  }

  if (/^\/usage\b/i.test(rawText) || rawText === "🔋 Usage IA") {
    await handleUsageMenu(env);
    return;
  }

  if (/^\/dossier\b/i.test(rawText) || rawText === "📦 Dossier en cours") {
    const project = await getProject(env, chatId);
    const assets = await listProjectAssets(env, chatId);
    if (!projectHasLaunchableContent(project, assets) && !project.mode) {
      await tgSend(env, "📦 Ton dossier projet est vide pour l'instant.\nEnvoie-moi un script, une idée ou choisis un format !", {
        reply_markup: buildFormatMenuInline(),
      });
      return;
    }
    await tgSend(env, summarizeProjectHtml(project, assets), {
      reply_markup: buildProjectKeyboard(project, assets),
    });
    return;
  }

  if (/^\/go\b/i.test(rawText)) {
    const project = await getProject(env, chatId);
    const assets = await listProjectAssets(env, chatId);
    if (!projectHasLaunchableContent(project, assets)) {
      await tgSend(env, "⚠️ Rien à lancer encore dans le dossier ! Envoie un sujet, un script ou une note vocale.");
      return;
    }
    const launched = await createBriefAndTriggerGenerate(env, chatId, project, assets);
    const meta = MODE_META[launched.mode] || { icon: "🎬", label: launched.mode };
    await tgSend(env, `${meta.icon} Génération <b>${escapeHtml(meta.label)}</b> lancée (${launched.brief.assets.length} média(s)).\n⏳ Suivi ci-dessous.`);
    return;
  }

  // Direct slash commands (/news, /concept, /chibi, /story3d, /pop, /docu, /saas, /montage)
  const cmdMatch = rawText.match(/^\/(new_news|news|new_concept|concept|chibi|story3d|pop|docu|saas|montage)\b(.*)$/is);
  if (cmdMatch) {
    await clearRevSession(env, chatId);
    let mode = cmdMatch[1].toLowerCase();
    if (mode === "new_news") mode = "news";
    if (mode === "new_concept") mode = "concept";
    const arg = (cmdMatch[2] || "").trim();
    const project = await getProject(env, chatId);
    const assets = await listProjectAssets(env, chatId);
    project.mode = mode;
    if (mode === "saas" && !project.aspect) project.aspect = "16:9";
    if (att.voiceFileId) project.voice_file_ids.push(att.voiceFileId);
    if (att.docFileId) {
      project.script_docs = Array.isArray(project.script_docs) ? project.script_docs : [];
      if (!project.script_docs.some((d) => d.file_id === att.docFileId) && project.script_docs.length < 4) {
        project.script_docs.push({
          file_id: att.docFileId,
          filename: att.docFilename || "script.pdf",
          mime: att.docMime || "application/pdf",
        });
      }
    }
    if (att.rushFileId) project.rush_file_id = att.rushFileId;
    if (att.rushUrl && mode === "montage") project.rush_url = att.rushUrl;

    if (!arg && !att.docFileId && !att.voiceFileId && !att.mediaFileId && !att.rushFileId) {
      await saveProject(env, chatId, project);
      const meta = MODE_META[mode];
      const hasData = projectHasLaunchableContent(project, assets);
      const body = hasData
        ? `${meta.icon} <b>Format basculé sur : ${escapeHtml(meta.label)}</b>\nTon script et tes médias sont conservés !\n\n${summarizeProjectHtml(project, assets)}`
        : `${meta.icon} <b>Format sélectionné : ${escapeHtml(meta.label)}</b>\n\n${meta.need}`;
      await tgSend(env, body, {
        reply_markup: buildProjectKeyboard(project, assets),
      });
      return;
    }

    // If user sent a script document or long text with the command, queue in project & show Launch button
    if (att.docFileId || (arg && (arg.length >= 220 || arg.includes("\n")))) {
      if (arg) {
        if (att.docFileId && arg.length < 220 && !arg.includes("\n")) {
          project.creative_notes = project.creative_notes ? `${project.creative_notes}\n${arg}`.trim() : arg;
        } else {
          project.user_script = arg;
        }
      }
      await saveProject(env, chatId, project);
      await tgSend(
        env,
        `📄 Script bien enregistré dans le dossier (<b>${escapeHtml(MODE_META[mode].label)}</b>).\n` +
          `Tu peux maintenant m'envoyer tes captures 📸 / icônes ou cliquer sur <b>🚀 Lancer</b> !\n\n${summarizeProjectHtml(project, assets)}`,
        { reply_markup: buildProjectKeyboard(project, assets) }
      );
      return;
    }

    if (arg && arg.toLowerCase() !== "auto") {
      project.topic = arg;
    }
    if (mode === "montage" && !project.rush_file_id && !project.rush_url) {
      await saveProject(env, chatId, project);
      await tgSend(env, "✂️ Envoie ta <b>vidéo brute (rush)</b> ici (≤ 20 Mo ou lien Google Drive).", {
        reply_markup: buildProjectKeyboard(project, assets),
      });
      return;
    }
    const launched = await createBriefAndTriggerGenerate(env, chatId, project, assets);
    const meta = MODE_META[launched.mode] || { icon: "🎬", label: launched.mode };
    await tgSend(env, `${meta.icon} Génération <b>${escapeHtml(meta.label)}</b> lancée !\n⏳ Suivi en direct ci-dessous.`);
    return;
  }

  // Every natural message, single photo/icon, voice note, script or reference video goes through the AI Producer Brain
  await runBrainAgent(env, chatId, att, "", replyCtx);
}

/* ==================== AI Image Endpoint + Legal / TikTok OAuth Pages ==================== */

async function handleAiImage(request, env) {
  if (request.method !== "POST") {
    return new Response("Method Not Allowed", { status: 405 });
  }
  if (!isValidInternalBearer(request, env)) {
    return new Response("Unauthorized", { status: 401 });
  }
  if (!env.AI) {
    return new Response("AI binding unavailable", { status: 503 });
  }

  let body;
  try {
    body = await request.json();
  } catch {
    return new Response("Invalid JSON", { status: 400 });
  }
  const prompt = String(body?.prompt || "").trim().slice(0, 600);
  if (!prompt) {
    return new Response("Prompt required", { status: 400 });
  }
  const steps = Math.min(Math.max(Number(body?.steps) || 4, 2), 8);

  let result;
  try {
    result = await env.AI.run("@cf/black-forest-labs/flux-1-schnell", { prompt, steps });
  } catch {
    result = await env.AI.run("@cf/bytedance/stable-diffusion-xl-lightning", { prompt });
  }

  if (result && typeof result.image === "string") {
    const bin = atob(result.image);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i += 1) {
      bytes[i] = bin.charCodeAt(i);
    }
    return new Response(bytes, {
      status: 200,
      headers: { "Content-Type": "image/jpeg", "Cache-Control": "no-store" },
    });
  }
  return new Response(result, {
    status: 200,
    headers: { "Content-Type": "image/png", "Cache-Control": "no-store" },
  });
}

function renderHtmlShell(title, bodyHtml) {
  return `<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>${escapeHtml(title)}</title>
  <style>
    body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0b1220; color: #e2e8f0; display: flex; min-height: 100vh; align-items: center; justify-content: center; padding: 24px; }
    .card { max-width: 680px; width: 100%; background: #132238; border: 1px solid #233858; border-radius: 16px; padding: 28px; box-shadow: 0 20px 50px rgba(0,0,0,0.45); }
    h1 { margin-top: 0; font-size: 1.5rem; color: #ffffff; }
    p, li { line-height: 1.6; color: #cbd5e1; }
    code { display: block; background: #09101d; border: 1px solid #2b4266; border-radius: 10px; padding: 14px; color: #38bdf8; font-size: 0.95rem; word-break: break-all; margin: 14px 0; }
    button { background: #2563eb; color: #fff; border: 0; border-radius: 10px; padding: 10px 18px; font-weight: 600; cursor: pointer; font-size: 0.95rem; }
    button:hover { background: #1d4ed8; }
    .muted { color: #94a3b8; font-size: 0.875rem; margin-top: 16px; }
  </style>
</head>
<body>
  <main class="card">${bodyHtml}</main>
</body>
</html>`;
}

function renderLegalPage(kind) {
  if (kind === "terms") {
    return renderHtmlShell(
      "Conditions d'utilisation — Actu Tech Publisher",
      `<h1>Conditions d'utilisation — Actu Tech Publisher</h1>
       <p><strong>Actu Tech Publisher</strong> est un outil privé d'automatisation éditoriale destiné exclusivement à la publication de vidéos courtes et éducatives sur la chaîne <strong>Actu Tech IA &amp; Cybersécurité</strong> (<code>@actutechia</code>).</p>
       <ul>
         <li>Utilisation strictement réservée au propriétaire autorisé de la chaîne.</li>
         <li>Publication réalisée uniquement via les API officielles TikTok Content Posting API avec consentement OAuth2 explicite de l'administrateur.</li>
         <li>Aucune fonctionnalité ouverte au public ni commercialisation de données tiers.</li>
       </ul>
       <p class="muted">Dernière mise à jour : 2026 — Actu Tech IA &amp; Cybersécurité.</p>`
    );
  }
  return renderHtmlShell(
    "Politique de confidentialité — Actu Tech Publisher",
    `<h1>Politique de confidentialité — Actu Tech Publisher</h1>
     <p><strong>Actu Tech Publisher</strong> respecte la confidentialité des données et applique le principe de minimisation stricte :</p>
     <ul>
       <li>Seuls les jetons OAuth2 autorisés par le propriétaire du compte TikTok <strong>@actutechia</strong> sont stockés de manière chiffrée pour envoyer les vidéos générées dans ses brouillons ou publications.</li>
       <li>Aucune donnée personnelle d'utilisateurs tiers n'est collectée, vendue ou partagée.</li>
       <li>L'accès peut être révoqué à tout moment depuis les paramètres de sécurité du compte TikTok.</li>
     </ul>
     <p class="muted">Contact : administrateur de la chaîne @actutechia.</p>`
  );
}

function renderTikTokCallbackPage(url) {
  const code = url.searchParams.get("code") || "";
  const scopes = url.searchParams.get("scopes") || "";
  const state = url.searchParams.get("state") || "";
  const error = url.searchParams.get("error") || "";
  const errorDesc = url.searchParams.get("error_description") || "";

  if (code) {
    return renderHtmlShell(
      "Autorisation TikTok reçue — Actu Tech Publisher",
      `<h1>✅ Autorisation TikTok reçue !</h1>
       <p>La connexion OAuth2 pour <strong>Actu Tech Publisher</strong> a réussi. Copie ce code ou reviens simplement dans le chat :</p>
       <code id="tiktok-code">${escapeHtml(code)}</code>
       ${scopes ? `<p class="muted">Scopes accordés : ${escapeHtml(scopes)}</p>` : ""}
       ${state ? `<p class="muted">État : ${escapeHtml(state)}</p>` : ""}
       <button id="copy-btn" type="button">Copier le code</button>
       <span id="copy-status" class="muted" style="margin-left:10px;"></span>
       <script>
         document.getElementById("copy-btn").addEventListener("click", async () => {
           const val = document.getElementById("tiktok-code").textContent || "";
           try {
             await navigator.clipboard.writeText(val);
             document.getElementById("copy-status").textContent = "Code copié !";
           } catch {
             document.getElementById("copy-status").textContent = "Sélectionne le code ci-dessus pour le copier.";
           }
         });
       </script>`
    );
  }

  if (error) {
    return renderHtmlShell(
      "Erreur d'autorisation TikTok — Actu Tech Publisher",
      `<h1>❌ Autorisation TikTok refusée ou échouée</h1>
       <p>Erreur : <strong>${escapeHtml(error)}</strong></p>
       ${errorDesc ? `<p>${escapeHtml(errorDesc)}</p>` : ""}
       <p class="muted">Reviens dans le chat pour relancer l'autorisation si besoin.</p>`
    );
  }

  return renderHtmlShell(
    "Callback TikTok — Actu Tech Publisher",
    `<h1>ℹ️ Endpoint de redirection TikTok OAuth2</h1>
     <p>Aucun code d'autorisation n'est présent dans l'URL actuelle.</p>
     <p class="muted">Cet endpoint attend les paramètres <code>?code=...</code> renvoyés par TikTok après validation.</p>`
  );
}
