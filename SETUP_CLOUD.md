# Guide de mise en production 100 % Cloud — Actu Tech / IA & Cybersécurité

Ce dépôt génère automatiquement **2 vidéos verticales par jour** (dans le style néo-brutaliste du skill `video-explicatif-tiktok`), te les envoie sur **Telegram** pour validation ou retouche (texte **ou note vocale 🎤**), puis publie en 1 clic sur **YouTube Shorts, Facebook Reels, Instagram Reels et TikTok**.

---

## Horaires automatiques (UTC+1)

- **11h00 (`0 10 * * *` UTC)** → **Vidéo 1 (`news`)** : Veille d'actualité IA, cybersécurité et tech (recherche web temps réel via Gemini + anti-doublon dans `data/history.json`), prête pour le pic de midi (`12h00–13h30`).
- **17h30 (`30 16 * * *` UTC)** → **Vidéo 2 (`concept`)** : Explication d'un concept clé informatique / dev / cybersécurité (puisé dans `config/topics.json` ou généré), prête pour le pic du soir (`18h30–20h30`).

---

## Étape 1 — Créer le bot Telegram & récupérer ton `CHAT_ID`

1. Sur Telegram, ouvre **`@BotFather`** et envoie `/newbot`.
2. Choisis un nom (ex. `Actu Tech Bot`) et un username (ex. `actu_tech_ia_bot`).
3. Copie le **`TELEGRAM_BOT_TOKEN`** fourni.
4. Ouvre une discussion avec ton nouveau bot et envoie-lui `Bonjour`.
5. Pour obtenir ton **`TELEGRAM_CHAT_ID`** numérique, envoie un message à `@userinfobot` (ou ouvre `https://api.telegram.org/bot<TOKEN>/getUpdates` dans ton navigateur).

---

## Étape 2 — Récupérer une clé API Gemini (gratuite)

1. Va sur [Google AI Studio](https://aistudio.google.com/).
2. Crée une clé API (**Create API Key**).
3. Note cette valeur pour le secret **`GEMINI_API_KEY`**.

---

## Étape 3 — Pousser `G:\video-tiktok` sur GitHub

1. Crée un nouveau dépôt sur GitHub (ex. `actu-tech-videos`).
   > **Important pour Instagram Reels** : l'API Instagram télécharge le `.mp4` depuis une URL publique. Avec un dépôt GitHub **public**, les *GitHub Releases* créées automatiquement fournissent gratuitement cette URL publique sans coût de stockage (aucune clé API ou secret n'est stocké dans le code, tout est dans *GitHub Secrets*).
2. Crée un **GitHub Personal Access Token (PAT)** (Settings → Developer settings → Fine-grained tokens ou Tokens classic) avec accès au dépôt (`repo` + `workflow`) — ce sera **`GITHUB_PAT`** pour le Worker Cloudflare.
3. Dans PowerShell (dans `G:\video-tiktok`) :

```powershell
cd G:\video-tiktok
git init
git add .
git commit -m "init: pipeline video cloud Actu Tech IA & Cyber"
git branch -M main
git remote add origin https://github.com/<TON_COMPTE>/<TON_DEPOT>.git
git push -u origin main
```

---

## Étape 4 — Déployer le webhook Telegram sur Cloudflare Workers (gratuit)

1. Édite `cloudflare-worker/wrangler.toml` et remplace `TON_COMPTE_GITHUB/TON_DEPOT` par ton vrai dépôt (ex. `"monpseudo/actu-tech-videos"`).
2. Installe Wrangler et déploie :

```powershell
cd G:\video-tiktok\cloudflare-worker
npm install
npx wrangler login
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_CHAT_ID
npx wrangler secret put TELEGRAM_WEBHOOK_SECRET
npx wrangler secret put GITHUB_PAT
npm run deploy
```

*(Pour `TELEGRAM_WEBHOOK_SECRET`, invente une phrase secrète aléatoire, ex. `mon_secret_webhook_2026`.)*

3. Copie l'URL affichée (ex. `https://actu-tech-telegram-webhook.<ton-sous-domaine>.workers.dev`) et enregistre-la auprès de Telegram :

```powershell
$BOT_TOKEN = "<TON_TELEGRAM_BOT_TOKEN>"
$WORKER_URL = "https://actu-tech-telegram-webhook.<ton-sous-domaine>.workers.dev"
$SECRET = "<TON_TELEGRAM_WEBHOOK_SECRET>"
Invoke-RestMethod -Uri "https://api.telegram.org/bot$BOT_TOKEN/setWebhook?url=$WORKER_URL&secret_token=$SECRET"
```

---

## Étape 5 — Configurer les GitHub Secrets

Dans ton dépôt GitHub → **Settings → Secrets and variables → Actions → New repository secret** :

### Secrets obligatoires (pour générer & valider sur Telegram)
| Secret | Description |
|---|---|
| `GEMINI_API_KEY` | Clé Google AI Studio |
| `TELEGRAM_BOT_TOKEN` | Token de `@BotFather` |
| `TELEGRAM_CHAT_ID` | Ton ID chat Telegram |

> **Synthèse vocale (`edge-tts` + fallback Piper)** : par défaut, les vidéos utilisent la voix neurale multilingue `fr-FR-RemyMultilingualNeural` via `edge-tts` (qui prononce naturellement le français et les termes anglais tech comme *GitHub*, *Vercel*, *Zero Trust*), avec bascule automatique sur Piper (`fr_FR-siwis-medium`) si Edge TTS est indisponible. Tu peux personnaliser la voix ou le moteur via `config/brand.json` (section `"tts"`) ou les variables `EDGE_TTS_VOICE`, `EDGE_TTS_RATE`, `TTS_PROVIDER`.

### Secrets réseaux sociaux (ajoute-les progressivement ; les plateformes non configurées sont simplement ignorées sans bloquer les autres)

#### 1. YouTube Shorts (`YouTube Data API v3` — gratuit)
1. Sur [Google Cloud Console](https://console.cloud.google.com/), crée un projet, active **YouTube Data API v3**.
2. Crée des identifiants **OAuth 2.0 (Application de bureau)** et récupère `YOUTUBE_CLIENT_ID` et `YOUTUBE_CLIENT_SECRET`.
3. En local dans `G:\video-tiktok`, génère ton `YOUTUBE_REFRESH_TOKEN` en 30 secondes :
   ```powershell
   pip install google-auth-oauthlib
   python -m automation.oauth_helper
   ```
4. Ajoute dans GitHub Secrets : `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN` (et optionnellement `YOUTUBE_PRIVACY` = `public` ou `unlisted`).

#### 2. Facebook Reels & Instagram Reels (`Meta Graph API` — gratuit)
1. Assure-toi que ton compte Instagram est en mode **Professionnel / Créateur** et lié à ta **Page Facebook**.
2. Sur [Meta for Developers](https://developers.facebook.com/), crée une app **Business**, ajoute les permissions `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`.
3. Récupère un **Page Access Token longue durée** (`META_PAGE_ACCESS_TOKEN`), l'ID de ta page (`META_PAGE_ID`) et l'ID du compte Instagram lié (`META_IG_USER_ID`).
4. Ajoute ces 3 secrets dans GitHub Secrets.

#### 3. TikTok (`Content Posting API v2` — gratuit)
1. Sur [TikTok for Developers](https://developers.tiktok.com/), crée une app avec le produit **Content Posting API** (`video.upload`, `video.publish`).
2. Par défaut, `TIKTOK_PUBLISH_MODE` vaut `inbox` : la vidéo est envoyée directement dans tes **brouillons / notifications TikTok** (fonctionne immédiatement sans audit TikTok).
3. Une fois ton app validée par TikTok, ajoute `TIKTOK_PUBLISH_MODE` = `direct` dans GitHub Secrets pour publier en direct.
4. Ajoute `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REFRESH_TOKEN` (ou `TIKTOK_ACCESS_TOKEN`).

---

## Étape 6 — Tester tout le circuit dès maintenant

1. Dans Telegram, envoie à ton bot :
   - `/new_news` → génère une vidéo d'actu en ~3 minutes et te l'envoie avec **`✅ Publier`**, **`✏️ Modifier`**, **`❌ Rejeter`**.
   - Clique sur **`✏️ Modifier`** puis envoie **une note vocale 🎤** (ex. *"Raccourcis la scène 2 et change le titre"*). Le bot la transcrit, régénère la **v2** et te la renvoie.
   - Clique sur **`✅ Publier`** → les 4 réseaux reçoivent la vidéo et tu reçois le bilan complet sur Telegram.
2. Pour imposer des sujets précis à l'avance, ajoute-les simplement dans `priority_queue` dans `config/topics.json` et pousse sur GitHub.

---

## Voix off (`edge-tts` + secours Piper)

- Par défaut, la synthèse vocale utilise **`edge-tts`** avec la voix **`fr-FR-RemyMultilingualNeural`** (configurée dans `config/brand.json`) pour prononcer naturellement le français et les termes techniques anglais.
- Si `edge-tts` est indisponible, le moteur bascule **automatiquement** sur **Piper (`fr_FR-siwis-medium`)** sans interrompre la génération.
- Tu peux changer de voix ou forcer Piper via variables d'environnement optionnelles (`EDGE_TTS_VOICE`, `EDGE_TTS_RATE`, `TTS_PROVIDER=piper`).

---

## Commandes de test local (dans `G:\video-tiktok`)

```powershell
# Vérifier la syntaxe de tous les scripts Python
python -m py_compile automation/*.py

# Vérifier le workflow complet sur un storyboard existant (nécessite Piper + FFmpeg installés)
# python -m automation.cli render-local --storyboard output/storyboard.json --out output/test.mp4
```
