---
name: xt-daily-workflow
description: End-to-end daily story reup and Facebook scheduling workflow in xt-work (reading pages.json/settings.json/daily index, reupping WordPress via Story Autogen API or story-wordpress, translating captions_i18n, and generating schedule.md + posting.html).
---

# XT Daily Workflow (`xt-work`)

Use this single skill when running or troubleshooting the daily story workflow in `xt-work`.

## Unattended Execution Rules

- **Never pause for confirmation** between stories or pipelines. Run end-to-end autonomously.
- Keep `batch_run.py` commands prefix-matchable (no `$()`, backticks, `&&`, or pipes) so IDE "Always allow" rules apply automatically.

## Data Sources (Single Source of Truth)

- `pages.json` (synced with `danh-sach-dang-bai.md`): Via & Page list (`via`, `code`, `country_code`, `country_name`, optional `page_name`, `image_slots`: `[]` or `["12", "17"]`, legacy `image_slot`, `active`, `note`). Managed via `manager.py` (`pages_store.py`).
- `settings.json`: Scheduling `slots` (`00, 12, 17, 22`), `image_slots` (`12, 17`), `default_cta_en`, and `countries` map (`name`, `lang`, `lang_name`, `wp_keys`, `flag`, `cta`).
- `daily/<YYYY-MM-DD>/`:
  - `index.json`: daily articles (`id`, `link`, `has_image`, `image_source`, `caption_file`, `status`, `pipelines`, `published`).
  - `captions/<id>.txt`: source captions (~1,500–2,000 words).
  - `images/<id>.<ext>`: uploaded images for `has_image: true` articles.

## Automated Execution Flow

1. **Read inputs for the target date:**
   - Load `settings.json` (`settings_store.load_settings`), `pages.json` (`pages_store.load_pages`), and `daily/<date>/index.json` (`daily_store.load_day`).
   - Target languages come from `settings["countries"]` (active pages) and each article's `pipelines`.

2. **Reup links to WordPress (auto-select mode) & translate `captions_i18n`:**
   - **Mode A — Local Story Autogen API (preferred when `http://127.0.0.1:8000` is running; 0 IDE WP translation tokens):**
     1. Check active pipelines if needed:
        `python3 .agents/skills/xt-daily-workflow/scripts/batch_run.py pipelines`
     2. Submit & wait (skips entries already having `url` or `post_id` in `published`, saves `.story-autogen-batch.state.json`, atomically updates `index.json`):
        `python3 .agents/skills/xt-daily-workflow/scripts/batch_run.py run-index daily/<date>/index.json --pipelines <comma-separated-names-or-codes> --wait`
     3. If timed out/interrupted, resume without re-submitting:
        `python3 .agents/skills/xt-daily-workflow/scripts/batch_run.py resume daily/<date>/.story-autogen-batch.state.json --wait`
     4. Never rerun a job with `uncertain_deliveries`; report it for manual WordPress inspection.
   - **Mode B — Standalone `story-wordpress` fallback (when Story Autogen backend is offline or agent translation is requested):**
     - Follow `story-wordpress/SKILL.md` and `references/translation.md` (`translate_io.py extract`/`assemble`, grouping 3–4 target languages per `flash`/low-thinking subagent).
     - When an article has both `daily/<date>/captions/<id>.txt` and a fetched WP body from the same story, translate **both** `caption` and the extracted WP `compact.json` inside the **same 3–4 language subagent** so character names, pronouns, and terminology stay consistent.
     - If `index.json` has a local `image_source` (`images/...`), resolve it to `<root>/daily/<date>/<image_source>` and pass as `image_path`; never retry on `publish` exit `4`.
   - **Caption translation rules (`daily/<date>/captions_i18n/<id>/<lang>.txt`):**
     - Localize **character names, writing style, and locations** naturally for each target country.
     - Preserve **full content and length** — do not shorten or omit any detail.
     - Translate the **hook sentence verbatim** and **do NOT capitalize/all-caps the hook** (keep normal sentence casing).
     - Skip translation when source language already matches the target language (copy `captions/<id>.txt` verbatim).

3. **Generate schedule & HTML posting console:**
   - Run `python3 schedule.py generate --date <YYYY-MM-DD>` (skips `active: false` pages, assigns `has_image` articles to all configured `image_slots`, balances collisions, carries `page_name`).
   - Run `python3 build_html.py --date <YYYY-MM-DD>` (outputs `daily/<date>/posting.html`).

4. **Manual user step (never automate Facebook login):**
   - User manages inputs via `python3 manager.py` (`http://127.0.0.1:8765`) and schedules posts on Facebook using `posting.html`.
