---
title: Actu Tech Video Pipeline
emoji: 🎬
colorFrom: yellow
colorTo: red
sdk: docker
app_port: 7860
pinned: false
---

# Actu Tech / IA & Cybersécurité — Pipeline Vidéo Cloud

Générateur automatique de vidéos verticales (9:16, style néo-brutaliste) propulsé par **Hugging Face Spaces (Docker)**, **Cloudflare Workers (Webhook Telegram + Cron Triggers)**, **Gemini**, **Edge TTS / Piper** et **FFmpeg**.

- **11h00 UTC+1 (`0 10 * * *`)** : Veille d'actualité IA, cybersécurité & tech (`news`)
- **17h30 UTC+1 (`30 16 * * *`)** : Explication d'un concept clé dev / cyber (`concept`)
- **Validation Telegram** : aperçu MP4 avec boutons `Publier`, `Modifier` (texte ou note vocale) et `Rejeter`.
