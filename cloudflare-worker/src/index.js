export default {
  async fetch(request, env) {
    if (request.method === "GET") {
      return new Response("Actu Tech Telegram Webhook OK", { status: 200 });
    }
    if (request.method !== "POST") {
      return new Response("Method Not Allowed", { status: 405 });
    }

    if (env.TELEGRAM_WEBHOOK_SECRET) {
      const hdr = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
      if (hdr !== env.TELEGRAM_WEBHOOK_SECRET) {
        return new Response("Unauthorized", { status: 401 });
      }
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
};

function isAuthorizedChat(chatId, env) {
  return String(chatId || "") === String(env.TELEGRAM_CHAT_ID || "").trim();
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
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

async function githubDispatch(env, eventType, payload) {
  const res = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_PAT}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "actu-tech-telegram-worker",
      "X-GitHub-Api-Version": "2022-11-28",
    },
    body: JSON.stringify({
      event_type: eventType,
      client_payload: payload,
    }),
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`GitHub dispatch ${eventType} failed (${res.status}): ${txt}`);
  }
}

async function githubTriggerGenerate(env, mode, topic = "") {
  const branch = env.GITHUB_BRANCH || "main";
  const res = await fetch(
    `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/generate.yml/dispatches`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_PAT}`,
        Accept: "application/vnd.github+json",
        "User-Agent": "actu-tech-telegram-worker",
        "X-GitHub-Api-Version": "2022-11-28",
      },
      body: JSON.stringify({
        ref: branch,
        inputs: {
          mode,
          topic,
          send_telegram: true,
        },
      }),
    }
  );
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`GitHub workflow_dispatch generate.yml failed (${res.status}): ${txt}`);
  }
}

async function handleCallback(cq, env) {
  const chatId = cq.message?.chat?.id;
  if (!isAuthorizedChat(chatId, env)) {
    await tgApi(env, "answerCallbackQuery", {
      callback_query_id: cq.id,
      text: "Accès non autorisé.",
      show_alert: true,
    });
    return;
  }

  const data = String(cq.data || "");
  const sep = data.indexOf(":");
  if (sep === -1) return;
  const action = data.slice(0, sep);
  const videoId = data.slice(sep + 1);

  if (action === "pub") {
    await tgApi(env, "answerCallbackQuery", {
      callback_query_id: cq.id,
      text: "Publication lancée sur les réseaux !",
    });
    await githubDispatch(env, "publish_video", { video_id: videoId });
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: chatId,
      message_id: cq.message.message_id,
      reply_markup: { inline_keyboard: [] },
    }).catch(() => {});
    await tgSend(
      env,
      `🚀 Publication lancée pour <code>[VID:${escapeHtml(videoId)}]</code>.\nTu recevras le rapport des 4 réseaux dans ~1 minute.`
    );
  } else if (action === "rej") {
    await tgApi(env, "answerCallbackQuery", {
      callback_query_id: cq.id,
      text: "Vidéo rejetée.",
    });
    await githubDispatch(env, "reject_video", { video_id: videoId });
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: chatId,
      message_id: cq.message.message_id,
      reply_markup: { inline_keyboard: [] },
    }).catch(() => {});
    await tgSend(env, `🗑️ Rejet en cours pour <code>[VID:${escapeHtml(videoId)}]</code>.`);
  } else if (action === "rev") {
    await tgApi(env, "answerCallbackQuery", {
      callback_query_id: cq.id,
      text: "Envoie ta correction par écrit ou note vocale.",
    });
    await tgSend(
      env,
      `✏️ <b>Modification demandée pour</b> <code>[VID:${escapeHtml(videoId)}]</code>\n\n` +
        `Réponds à <b>ce message</b> avec :\n` +
        `• un message texte ✍️, ou\n` +
        `• une note vocale 🎤\n` +
        `pour expliquer ce qu'il faut changer.`,
      {
        reply_markup: {
          force_reply: true,
          selective: true,
          input_field_placeholder: "Écris ou enregistre ta correction...",
        },
      }
    );
  }
}

async function handleMessage(msg, env) {
  const chatId = msg.chat?.id;
  if (!isAuthorizedChat(chatId, env)) {
    return;
  }

  const text = (msg.text || "").trim();

  if (text.startsWith("/help") || text.startsWith("/start")) {
    await tgSend(
      env,
      `🤖 <b>Actu Tech / IA & Cybersécurité — Contrôle Cloud</b>\n\n` +
        `• <b>Génération auto</b> : 11h00 (Actu) et 17h30 (Concept) UTC+1\n` +
        `• <code>/new_news [sujet optionnel]</code> — Générer une vidéo d'actualité maintenant\n` +
        `• <code>/new_concept [sujet optionnel]</code> — Générer une vidéo concept maintenant\n` +
        `• <b>Modifier une vidéo</b> : clique sur ✏️ <i>Modifier</i> ou réponds directement (texte ou vocal 🎤) au message de la vidéo.`
    );
    return;
  }

  if (text.startsWith("/new_news")) {
    const topic = text.replace(/^\/new_news\s*/i, "").trim();
    await githubTriggerGenerate(env, "news", topic);
    await tgSend(
      env,
      `🎬 Génération d'une vidéo <b>Actu IA/Tech</b> lancée${topic ? ` sur : <i>${escapeHtml(topic)}</i>` : ""}.\nTu la recevras ici dans ~3–4 minutes.`
    );
    return;
  }

  if (text.startsWith("/new_concept")) {
    const topic = text.replace(/^\/new_concept\s*/i, "").trim();
    await githubTriggerGenerate(env, "concept", topic);
    await tgSend(
      env,
      `🧠 Génération d'une vidéo <b>Concept Tech</b> lancée${topic ? ` sur : <i>${escapeHtml(topic)}</i>` : ""}.\nTu la recevras ici dans ~3–4 minutes.`
    );
    return;
  }

  const replyParent = msg.reply_to_message;
  if (replyParent) {
    const sourceText = `${replyParent.text || ""}\n${replyParent.caption || ""}`;
    const match = sourceText.match(/\[VID:([a-zA-Z0-9_-]+)\]/);
    if (match) {
      const videoId = match[1];
      const feedbackText = (msg.text || msg.caption || "").trim();
      const voiceFileId = msg.voice?.file_id || msg.audio?.file_id || "";

      if (!feedbackText && !voiceFileId) {
        await tgSend(env, "⚠️ Envoie un message texte ou une note vocale pour modifier la vidéo.");
        return;
      }

      await githubDispatch(env, "revise_video", {
        video_id: videoId,
        feedback_text: feedbackText,
        voice_file_id: voiceFileId,
      });

      const kind = voiceFileId ? "🎤 Note vocale" : "✍️ Correction texte";
      await tgSend(
        env,
        `🛠️ ${kind} reçue pour <code>[VID:${escapeHtml(videoId)}]</code>.\n` +
          `Je retravaille le montage et je te renvoie la nouvelle version ici dans ~3 minutes !`
      );
    }
  }
}
