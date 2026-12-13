const MODE_META = {
  news: { label: "Actu Cinéma", icon: "📰", need: "Envoie le sujet d'actu (texte, vocal 🎤 ou photo), ou clique sur <b>Sujet auto</b> (RSS du jour)." },
  concept: { label: "Concept UI", icon: "🧠", need: "Quel concept tech dois-je expliquer ? (ou clique sur <b>Sujet auto</b>)." },
  chibi: { label: "Tuto Chibi", icon: "🧑‍💻", need: "Donne le nom de l'outil / lien GitHub / sujet du tuto (tu peux aussi joindre une capture d'écran 📸)." },
  story3d: { label: "Story 3D Cutaway", icon: "🧊", need: "Quelle histoire ou question « Que se passe-t-il si… » veux-tu en 3D ? (ou clique sur <b>Sujet auto</b>)." },
  pop: { label: "Pop Mascotte", icon: "💥", need: "Quel sujet veux-tu vulgariser en style Pop + Mascotte ? (ou clique sur <b>Sujet auto</b>)." },
  docu: { label: "Docu Éditorial", icon: "🏛️", need: "Quel sujet documentaire veux-tu traiter (chiffres, contexte ou photo optionnelle) ?" },
  saas: { label: "Produit SaaS", icon: "✨", need: "Décris ton application/service (+ logo ou capture d'écran optionnelle 📸) et choisis le format ci-dessous." },
  montage: { label: "Studio Montage", icon: "✂️", need: "Envoie ta <b>vidéo brute (rush)</b> ici (max 20 Mo sur Telegram, ou un lien Google Drive public) avec tes consignes optionnelles." },
};

const BOT_COMMANDS = [
  { command: "menu", description: "🎬 Ouvrir le menu visuel des 8 formats" },
  { command: "news", description: "📰 Actu Tech & Cyber (Docu Cinéma)" },
  { command: "concept", description: "🧠 Explication Concept (Apple UI)" },
  { command: "chibi", description: "🧑‍💻 Tuto Outil / GitHub (Blueprint + Chibi)" },
  { command: "story3d", description: "🧊 Story 3D Cutaway (Zack D Films)" },
  { command: "pop", description: "💥 Explicatif Pop + Mascotte" },
  { command: "docu", description: "🏛️ Documentaire Éditorial 1/4–4/4" },
  { command: "saas", description: "✨ Motion Design Produit / SaaS" },
  { command: "montage", description: "✂️ Studio Montage (Rush vidéo réel)" },
  { command: "status", description: "📊 Statut du pipeline cloud" },
  { command: "cancel", description: "❌ Annuler la demande en cours" },
];

const PERSISTENT_KEYBOARD = {
  keyboard: [[{ text: "🎬 Menu Formats" }], [{ text: "📊 Statut" }, { text: "❌ Annuler" }]],
  resize_keyboard: true,
  is_persistent: true,
};

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/ai/image") {
      return handleAiImage(request, env);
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
      return new Response("Actu Tech Telegram Webhook OK (8 formats + Menu)", { status: 200 });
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

    return new Response("OK", { status: 200 });
  },

  async scheduled(event, env, ctx) {
    const mode = event.cron === "30 16 * * *" ? "concept" : "news";
    ctx.waitUntil(
      (async () => {
        try {
          await triggerGenerate(env, mode, {});
        } catch (err) {
          console.error("Scheduled error:", err);
          await tgSend(env, `⚠️ Erreur planification (${mode}) : ${escapeHtml(String(err.message || err))}`);
        }
      })()
    );
  },
};

function isAuthorizedChat(chatId, env) {
  return String(chatId || "") === String(env.TELEGRAM_CHAT_ID || "").trim();
}

function escapeHtml(text) {
  return String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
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
  return tgApi(env, "sendMessage", {
    chat_id: env.TELEGRAM_CHAT_ID,
    text,
    parse_mode: "HTML",
    ...extra,
  });
}

async function getWizardState(env, chatId) {
  if (!env.BOT_STATE) return null;
  const raw = await env.BOT_STATE.get(`wizard:${chatId}`);
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

async function setWizardState(env, chatId, state) {
  if (!env.BOT_STATE) return;
  await env.BOT_STATE.put(`wizard:${chatId}`, JSON.stringify(state), { expirationTtl: 1800 });
}

async function clearWizardState(env, chatId) {
  if (!env.BOT_STATE) return;
  await env.BOT_STATE.delete(`wizard:${chatId}`);
}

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

function buildWizardPromptKeyboard(mode, aspect = "9:16") {
  const rows = [];
  if (mode === "saas") {
    const l16 = aspect === "16:9" ? "✅ 16:9 Paysage" : "📺 16:9 Paysage";
    const l9 = aspect === "9:16" ? "✅ 9:16 Vertical" : "📱 9:16 Vertical";
    rows.push([
      { text: l16, callback_data: "w_aspect:saas:16:9" },
      { text: l9, callback_data: "w_aspect:saas:9:16" },
    ]);
  }
  if (["news", "concept", "story3d", "pop", "chibi", "docu", "saas"].includes(mode)) {
    rows.push([{ text: "⚡ Sujet auto", callback_data: "w_auto" }]);
  }
  rows.push([{ text: "❌ Annuler", callback_data: "w_cancel" }]);
  return { inline_keyboard: rows };
}

async function sendMainMenu(env) {
  const synced = env.BOT_STATE ? await env.BOT_STATE.get("menu_cmds_v1") : null;
  if (!synced) {
    const res = await tgApi(env, "setMyCommands", { commands: BOT_COMMANDS }).catch(() => null);
    if (res?.ok && env.BOT_STATE) {
      await env.BOT_STATE.put("menu_cmds_v1", "1", { expirationTtl: 86400 });
    }
  }
  await tgSend(
    env,
    "🎬 <b>Studio Actu Tech — Choisis un format vidéo</b>\n\n" +
      "Appuie simplement sur un bouton ci-dessous, puis envoie ton sujet, une note vocale 🎤, une capture 📸 ou un rush vidéo.",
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

async function triggerGenerate(env, mode, opts = {}) {
  const topic = typeof opts === "string" ? opts : String(opts.topic || "");
  const mediaFileId = typeof opts === "object" ? String(opts.media_file_id || "") : "";
  const rushFileId = typeof opts === "object" ? String(opts.rush_file_id || "") : "";
  const rushUrl = typeof opts === "object" ? String(opts.rush_url || "") : "";
  const voiceFileId = typeof opts === "object" ? String(opts.voice_file_id || "") : "";
  const aspect = typeof opts === "object" ? String(opts.aspect || "") : "";

  if (isCircleCiEnabled(env)) {
    return triggerCircleCi(env, {
      action: "generate",
      mode,
      topic_b64: utf8ToBase64(topic),
      media_file_id: mediaFileId,
      rush_file_id: rushFileId,
      rush_url_b64: utf8ToBase64(rushUrl),
      voice_file_id: voiceFileId,
      aspect,
    });
  }
  throw new Error("CIRCLECI_TOKEN ou CIRCLECI_PROJECT_SLUG manquant.");
}

async function triggerAction(env, action, payload) {
  if (!isCircleCiEnabled(env)) {
    throw new Error("CIRCLECI_TOKEN manquant.");
  }
  if (action === "publish_video") {
    return triggerCircleCi(env, { action: "publish", video_id: payload.video_id });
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
    `🟢 <b>Mode CircleCI actif (8 formats prêts)</b>\n` +
      `• Dernier pipeline : <code>${escapeHtml(latestTxt)}</code>\n` +
      `• Crons auto : <b>11h00</b> (Actu) et <b>17h30</b> (Concept) UTC+1`
  );
}

async function startModeWizard(env, chatId, mode, initialState = {}) {
  const meta = MODE_META[mode] || MODE_META.news;
  const aspect = initialState.aspect || (mode === "saas" ? "16:9" : "9:16");
  const state = {
    mode,
    topic: initialState.topic || "",
    media_file_id: initialState.media_file_id || "",
    rush_file_id: initialState.rush_file_id || "",
    rush_url: initialState.rush_url || "",
    voice_file_id: initialState.voice_file_id || "",
    aspect,
  };
  await setWizardState(env, chatId, state);
  await tgSend(
    env,
    `${meta.icon} <b>Format sélectionné : ${escapeHtml(meta.label)}</b>\n\n${meta.need}`,
    { reply_markup: buildWizardPromptKeyboard(mode, aspect) }
  );
}

async function launchAndConfirm(env, chatId, state) {
  await clearWizardState(env, chatId);
  await triggerGenerate(env, state.mode, state);
  const meta = MODE_META[state.mode] || { icon: "🎬", label: state.mode };
  const extra = state.topic
    ? ` sur : <i>${escapeHtml(state.topic.slice(0, 120))}</i>`
    : state.voice_file_id
    ? " (d'après ta note vocale 🎤)"
    : " (sujet auto)";
  await tgSend(
    env,
    `${meta.icon} Génération <b>${escapeHtml(meta.label)}</b> lancée${extra}.\n⏳ Suivi en direct ci-dessous dans quelques secondes.`
  );
}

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
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: `Format ${MODE_META[mode].label}` });
    await startModeWizard(env, chatId, mode);
    return;
  }

  if (data.startsWith("w_aspect:")) {
    const [, mode, ratio] = data.split(":");
    const state = (await getWizardState(env, chatId)) || { mode: mode || "saas" };
    state.aspect = ratio === "16:9" ? "16:9" : "9:16";
    await setWizardState(env, chatId, state);
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: `Ratio ${state.aspect} sélectionné` });
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: chatId,
      message_id: cq.message.message_id,
      reply_markup: buildWizardPromptKeyboard(state.mode, state.aspect),
    }).catch(() => {});
    return;
  }

  if (data === "w_auto") {
    const state = await getWizardState(env, chatId);
    if (!state) {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Session expirée, rouvre /menu." });
      return;
    }
    if (state.mode === "montage" && !state.rush_file_id && !state.rush_url) {
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cq.id,
        text: "Le mode Montage exige ta vidéo brute d'abord.",
        show_alert: true,
      });
      return;
    }
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Lancement en mode auto !" });
    await launchAndConfirm(env, chatId, state);
    return;
  }

  if (data === "w_cancel") {
    await clearWizardState(env, chatId);
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Demande annulée." });
    await tgSend(env, "❌ Demande annulée. Appuie sur <b>🎬 Menu Formats</b> quand tu veux.");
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
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Envoie ta correction par écrit ou note vocale." });
    await tgSend(
      env,
      `✏️ <b>Modification demandée pour</b> <code>[VID:${escapeHtml(videoId)}]</code>\n\nRéponds à <b>ce message</b> avec un texte ✍️ ou une note vocale 🎤.`,
      { reply_markup: { force_reply: true, selective: true, input_field_placeholder: "Écris ou enregistre ta correction..." } }
    );
  }
}

function extractAttachments(msg) {
  const rawText = (msg.text || msg.caption || "").trim();
  const photos = Array.isArray(msg.photo) ? msg.photo : [];
  let mediaFileId = photos.length ? photos[photos.length - 1].file_id : "";
  let rushFileId = msg.video?.file_id || "";
  let rushSize = Number(msg.video?.file_size || 0);

  if (msg.document) {
    const mime = String(msg.document.mime_type || "").toLowerCase();
    if (mime.startsWith("image/") && !mediaFileId) {
      mediaFileId = msg.document.file_id;
    } else if (mime.startsWith("video/") && !rushFileId) {
      rushFileId = msg.document.file_id;
      rushSize = Number(msg.document.file_size || 0);
    }
  }
  const voiceFileId = msg.voice?.file_id || msg.audio?.file_id || "";
  const urlMatch = rawText.match(/https?:\/\/[^\s]+/i);
  const rushUrl = urlMatch ? urlMatch[0] : "";
  return { rawText, mediaFileId, rushFileId, rushSize, voiceFileId, rushUrl };
}

async function handleMessage(msg, env) {
  const chatId = msg.chat?.id;
  if (!isAuthorizedChat(chatId, env)) return;

  const att = extractAttachments(msg);
  const rawText = att.rawText;

  // Reply to an existing [VID:...] takes priority for revisions
  const replyParent = msg.reply_to_message;
  if (replyParent) {
    const sourceText = `${replyParent.text || ""}\n${replyParent.caption || ""}`;
    const match = sourceText.match(/\[VID:([a-zA-Z0-9_-]+)\]/);
    if (match) {
      const videoId = match[1];
      if (!rawText && !att.voiceFileId) {
        await tgSend(env, "⚠️ Envoie un message texte ou une note vocale pour modifier la vidéo.");
        return;
      }
      await triggerAction(env, "revise_video", {
        video_id: videoId,
        feedback_text: rawText,
        voice_file_id: att.voiceFileId,
      });
      const kind = att.voiceFileId ? "🎤 Note vocale" : "✍️ Correction texte";
      await tgSend(env, `🛠️ ${kind} reçue pour <code>[VID:${escapeHtml(videoId)}]</code>.\nJe retravaille la vidéo !`);
      return;
    }
  }

  if (/^\/(start|menu|help)\b/i.test(rawText) || rawText === "🎬 Menu Formats") {
    await clearWizardState(env, chatId);
    await sendMainMenu(env);
    return;
  }

  if (/^\/status\b/i.test(rawText) || rawText === "📊 Statut") {
    await handleStatus(env);
    return;
  }

  if (/^\/cancel\b/i.test(rawText) || rawText === "❌ Annuler") {
    await clearWizardState(env, chatId);
    await tgSend(env, "❌ Demande annulée. Appuie sur <b>🎬 Menu Formats</b> quand tu es prêt.");
    return;
  }

  // Check Telegram 20 MB Bot API file size limit for uploaded videos
  if (att.rushFileId && att.rushSize > 20 * 1024 * 1024) {
    await tgSend(
      env,
      "⚠️ Cette vidéo dépasse <b>20 Mo</b> (limite de l'API Bot Telegram).\n" +
        "Compresse-la un peu ou envoie-moi un <b>lien Google Drive public</b> ici !"
    );
    return;
  }

  // Direct slash commands (/news, /concept, /chibi, /story3d, /pop, /docu, /saas, /montage)
  const cmdMatch = rawText.match(/^\/(new_news|news|new_concept|concept|chibi|story3d|pop|docu|saas|montage)\b(.*)$/is);
  if (cmdMatch) {
    let mode = cmdMatch[1].toLowerCase();
    if (mode === "new_news") mode = "news";
    if (mode === "new_concept") mode = "concept";
    const arg = (cmdMatch[2] || "").trim();

    if (mode === "montage") {
      if (!att.rushFileId && !att.rushUrl) {
        await startModeWizard(env, chatId, "montage", { topic: arg });
        return;
      }
      await launchAndConfirm(env, chatId, {
        mode: "montage",
        topic: arg.replace(att.rushUrl, "").trim(),
        rush_file_id: att.rushFileId,
        rush_url: att.rushUrl,
        aspect: "9:16",
      });
      return;
    }

    if (!arg && !att.voiceFileId && !att.mediaFileId && mode !== "news") {
      await startModeWizard(env, chatId, mode);
      return;
    }
    await launchAndConfirm(env, chatId, {
      mode,
      topic: arg.toLowerCase() === "auto" ? "" : arg,
      media_file_id: att.mediaFileId,
      voice_file_id: att.voiceFileId,
      aspect: mode === "saas" ? "16:9" : "9:16",
    });
    return;
  }

  // Stateful wizard flow
  const wiz = await getWizardState(env, chatId);
  if (wiz && wiz.mode) {
    if (att.mediaFileId) wiz.media_file_id = att.mediaFileId;
    if (att.rushFileId) wiz.rush_file_id = att.rushFileId;
    if (att.rushUrl && wiz.mode === "montage") wiz.rush_url = att.rushUrl;
    if (att.voiceFileId) wiz.voice_file_id = att.voiceFileId;
    if (rawText) {
      const cleaned = wiz.mode === "montage" && att.rushUrl ? rawText.replace(att.rushUrl, "").trim() : rawText;
      if (cleaned) {
        wiz.topic = wiz.topic ? `${wiz.topic} ${cleaned}`.trim() : cleaned;
      }
    }

    if (wiz.mode === "montage") {
      if (!wiz.rush_file_id && !wiz.rush_url) {
        await setWizardState(env, chatId, wiz);
        await tgSend(
          env,
          "📝 Consignes bien notées !\nEnvoie-moi maintenant ta <b>vidéo brute (rush)</b> (≤ 20 Mo ou lien Google Drive).",
          { reply_markup: buildWizardPromptKeyboard("montage", wiz.aspect) }
        );
        return;
      }
      await launchAndConfirm(env, chatId, wiz);
      return;
    }

    // Other 7 formats: if user sent ONLY a photo so far, save it and ask for topic/voice
    if (!wiz.topic && !wiz.voice_file_id && wiz.media_file_id) {
      await setWizardState(env, chatId, wiz);
      await tgSend(
        env,
        "📸 Image / logo bien reçu !\nÉcris-moi maintenant le sujet / message de la vidéo (ou envoie une note vocale 🎤, ou clique sur ⚡ <b>Sujet auto</b>).",
        { reply_markup: buildWizardPromptKeyboard(wiz.mode, wiz.aspect) }
      );
      return;
    }

    if (wiz.topic.toLowerCase() === "auto") wiz.topic = "";
    await launchAndConfirm(env, chatId, wiz);
    return;
  }

  // Fallback when user sends random text or video outside any active menu session
  await sendMainMenu(env);
}

async function handleAiImage(request, env) {
  if (request.method !== "POST") {
    return new Response("Method Not Allowed", { status: 405 });
  }
  const expected = String(env.IMAGE_API_SECRET || env.RUNNER_API_SECRET || env.TELEGRAM_WEBHOOK_SECRET || "").trim();
  const auth = request.headers.get("Authorization") || "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
  if (!expected || token !== expected) {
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
