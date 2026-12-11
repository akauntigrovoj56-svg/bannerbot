# BannerBot — Telegram video banner editor

## Features
- Banner image, GIF or video with green-screen chromakey.
- Freeze-frame pause in the source video at user-provided timestamps.
- Optional separate audio/voiceover; otherwise uses audio from the banner video.
- Manual duration (1–120 sec) or automatic duration (voice track, then banner video; still images default to 5 sec).
- Multiple insertion timestamps.
- Neon PostgreSQL database, subscriptions, Stars payment request workflow and admin panel.

## 1. Create Neon database
1. Create a project at https://neon.tech.
2. Open **Connect**, choose pooled connection string if offered, and copy it.
3. In Render environment variables set `DATABASE_URL` to that full connection string. Keep `sslmode=require`.

## 2. GitHub
1. Create a new private or public repository.
2. Upload all files from this folder (including Dockerfile and render.yaml).
3. Never upload `.env` or paste your bot token into GitHub.

## 3. Render
1. Create a **Blueprint** from the GitHub repository, or create a Background Worker using Docker.
2. Add environment variables: `BOT_TOKEN`, `ADMIN_IDS`, `DATABASE_URL`, `SELLER`.
3. Deploy. The bot uses polling; no public web server or PORT is required.

## 4. Admin
Send `/admin` to the bot from an ID listed in `ADMIN_IDS`.

## Duration rules
- Automatic: separate voice/audio duration takes priority; otherwise banner video duration; for a still image without audio, 5 seconds.
- Manual: user enters 1–120 seconds. Banner video loops visually if it is shorter than the chosen duration.
- At each timestamp the source video freezes, the banner is composited, and the selected audio is played. The original source audio is omitted during the advertising pause and resumes afterwards.

## Telegram file limits
Without a local Telegram Bot API server, bot downloads are limited to 20 MB and outgoing video size is limited by the regular Bot API. For larger files, use a VPS and a self-hosted Telegram Bot API; Render Free is not a suitable place for that additional service.

## Notes
- Render Free workers may have availability/sleep limitations and are not intended for sustained video transcoding.
- Neon free database may have compute/usage limits. Do not delete the Neon project if you want to preserve users and subscriptions.
- The first video is free; successful processing consumes it. Failed jobs do not consume the free use.
