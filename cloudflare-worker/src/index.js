export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/ai/image") {
      return handleAiImage(request, env);
    }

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

  async scheduled(event, env, ctx) {
    const mode = event.cron === "30 16 * * *" ? "concept" : "news";
    ctx.waitUntil(
      (async () => {
        try {
          await triggerGenerate(env, mode, "");
        } catch (err) {
          console.error("Scheduled error:", err);
          await tgSend(
            env,
            `⚠️ Erreur planification (${mode}) : ${escapeHtml(String(err.message || err))}`
          );
        }
      })()
    );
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
  return Boolean(
    String(env.CIRCLECI_TOKEN || "").trim() &&
      String(env.CIRCLECI_PROJECT_SLUG || "").trim()
  );
}

function getRunnerBaseUrl(env) {
  return String(env.RUNNER_URL || "").trim().replace(/\/+$/, "");
}

function getRunnerSecret(env) {
  return String(env.RUNNER_API_SECRET || env.TELEGRAM_WEBHOOK_SECRET || "").trim();
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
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
    body: JSON.stringify({
      branch,
      parameters,
    }),
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`CircleCI trigger failed (${res.status}): ${txt.slice(0, 300)}`);
  }
  return res.json();
}

async function callRunner(env, path, payload) {
  const base = getRunnerBaseUrl(env);
  const secret = getRunnerSecret(env);
  if (!secret) {
    throw new Error("RUNNER_API_SECRET / TELEGRAM_WEBHOOK_SECRET manquant.");
  }
  const url = `${base}${path}`;
  const init = {
    method: "POST",
    headers: {
      Authorization: `Bearer ${secret}`,
      "Content-Type": "application/json",
      "User-Agent": "actu-tech-telegram-worker",
    },
    body: JSON.stringify(payload),
  };

  let res = await fetch(url, init);
  if (res.status === 502 || res.status === 503 || res.status === 504) {
    await sleep(2000);
    res = await fetch(url, init);
  }
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`Runner ${path} failed (${res.status}): ${txt.slice(0, 300)}`);
  }
  return res.json();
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

async function triggerGenerate(env, mode, topic = "") {
  if (isCircleCiEnabled(env)) {
    return triggerCircleCi(env, {
      action: "generate",
      mode,
      topic_b64: utf8ToBase64(topic),
    });
  }
  if (getRunnerBaseUrl(env)) {
    return callRunner(env, "/api/generate", {
      mode,
      topic,
      send_telegram: true,
    });
  }
  return githubTriggerGenerate(env, mode, topic);
}

async function triggerAction(env, action, payload) {
  if (isCircleCiEnabled(env)) {
    if (action === "publish_video") {
      return triggerCircleCi(env, {
        action: "publish",
        video_id: payload.video_id,
      });
    }
    if (action === "reject_video") {
      return triggerCircleCi(env, {
        action: "reject",
        video_id: payload.video_id,
      });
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
  if (getRunnerBaseUrl(env)) {
    const routes = {
      publish_video: "/api/publish",
      reject_video: "/api/reject",
      revise_video: "/api/revise",
    };
    const path = routes[action];
    if (!path) {
      throw new Error(`Action runner inconnue : ${action}`);
    }
    return callRunner(env, path, payload);
  }
  return githubDispatch(env, action, payload);
}

async function handleStatus(env) {
  if (isCircleCiEnabled(env)) {
    const slug = String(env.CIRCLECI_PROJECT_SLUG || "").trim();
    const token = String(env.CIRCLECI_TOKEN || "").trim();
    try {
      const res = await fetch(`https://circleci.com/api/v2/project/${slug}/pipeline`, {
        headers: {
          "Circle-Token": token,
          Accept: "application/json",
          "User-Agent": "actu-tech-telegram-worker",
        },
      });
      if (!res.ok) {
        await tgSend(
          env,
          `🟡 CircleCI configuré (<code>${escapeHtml(slug)}</code>) mais API HTTP <code>${res.status}</code>.`
        );
        return;
      }
      const data = await res.json();
      const latest = (data.items || [])[0];
      const latestTxt = latest
        ? `#${latest.number} • ${latest.state} (${latest.created_at})`
        : "aucun pipeline encore lancé";
      await tgSend(
        env,
        `🟢 <b>Mode CircleCI actif</b> (<code>${escapeHtml(slug)}</code>)\n` +
          `• Dernier pipeline : <code>${escapeHtml(latestTxt)}</code>\n` +
          `• Crons auto : <b>11h00</b> (Actu) et <b>17h30</b> (Concept) UTC+1`
      );
    } catch (err) {
      await tgSend(env, `🔴 Erreur CircleCI : ${escapeHtml(String(err.message || err))}`);
    }
    return;
  }

  const base = getRunnerBaseUrl(env);
  if (!base) {
    await tgSend(
      env,
      `⚙️ <b>Mode actuel :</b> GitHub Actions (<code>${escapeHtml(env.GITHUB_REPO || "non défini")}</code>)\n` +
        `<i>Ajoute le secret CIRCLECI_TOKEN sur Cloudflare pour activer CircleCI.</i>`
    );
    return;
  }
  try {
    const res = await fetch(`${base}/health`, {
      headers: { "User-Agent": "actu-tech-telegram-worker" },
    });
    if (!res.ok) {
      await tgSend(env, `🟡 Runner joignable mais statut HTTP <code>${res.status}</code> (${escapeHtml(base)}).`);
      return;
    }
    const data = await res.json();
    const cur = data.current_job
      ? `${data.current_job.type}${data.current_job.mode ? ` (${data.current_job.mode})` : ""}`
      : "aucune";
    const last = data.last_job
      ? `${data.last_job.type} → ${data.last_job.status}`
      : "aucune";
    await tgSend(
      env,
      `🟢 <b>Runner en ligne</b>\n` +
        `• URL : ${escapeHtml(base)}\n` +
        `• File d'attente : <b>${Number(data.queue_size || 0)}</b>\n` +
        `• Tâche en cours : <code>${escapeHtml(cur)}</code>\n` +
        `• Dernière tâche : <code>${escapeHtml(last)}</code>`
    );
  } catch (err) {
    await tgSend(env, `🔴 Runner injoignable : ${escapeHtml(String(err.message || err))}`);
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
    await triggerAction(env, "publish_video", { video_id: videoId });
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
    await triggerAction(env, "reject_video", { video_id: videoId });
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
        `• <code>/status</code> — Vérifier l'état du pipeline cloud\n` +
        `• <b>Modifier une vidéo</b> : clique sur ✏️ <i>Modifier</i> ou réponds directement (texte ou vocal 🎤) au message de la vidéo.`
    );
    return;
  }

  if (text.startsWith("/status")) {
    await handleStatus(env);
    return;
  }

  if (text.startsWith("/new_news")) {
    const topic = text.replace(/^\/new_news\s*/i, "").trim();
    await triggerGenerate(env, "news", topic);
    await tgSend(
      env,
      `🎬 Génération d'une vidéo <b>Actu IA/Tech</b> lancée${topic ? ` sur : <i>${escapeHtml(topic)}</i>` : ""}.\nTu la recevras ici dans ~3–4 minutes.`
    );
    return;
  }

  if (text.startsWith("/new_concept")) {
    const topic = text.replace(/^\/new_concept\s*/i, "").trim();
    await triggerGenerate(env, "concept", topic);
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

      await triggerAction(env, "revise_video", {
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

async function handleAiImage(request, env) {
  if (request.method !== "POST") {
    return new Response("Method Not Allowed", { status: 405 });
  }
  const expected = String(
    env.IMAGE_API_SECRET || env.RUNNER_API_SECRET || env.TELEGRAM_WEBHOOK_SECRET || ""
  ).trim();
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
