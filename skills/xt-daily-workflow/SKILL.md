---
name: xt-daily-workflow
description: Prepare daily story reups, localized captions, and a manual Facebook posting schedule for xt-work. Supports the full day or an individual stage.
---

# XT Daily Workflow

Run from the `xt-work` root. Use the date and stages the user requested. A schedule-only request generates the schedule and console. A caption-only request uses the existing schedule or generates one if missing, then prepares the needed captions and console. Run WordPress reups only when the user requests them. Continue through the authorized batch without per-story confirmation.

## Prepare the schedule

Use `pages.json` for active pages, `settings_store.load_settings` for scheduling defaults and country mappings, and `daily/<date>/index.json` for stories, destinations and receipts. `manager.py` maintains the day inputs. Run `python3 schedule.py generate --date <date>`. This preserves posting progress unless `--reset` is supplied. Run `python3 build_html.py --date <date> --missing-captions` for the exact missing article/language pairs in the schedule.

## Reup to WordPress

Prefer the local Story Autogen API at `http://127.0.0.1:8000`. Run the following commands directly so any existing IDE command approvals can apply.

- Preview via `python3 .agents/skills/xt-daily-workflow/scripts/batch_run.py run-index daily/<date>/index.json --dry-run`. Add `--ids` or `--pipelines` to narrow the run. An article's explicit pipelines take precedence. If it has none, the runner uses the WordPress mappings of active pages. Resolve missing or ambiguous destinations before submission.
- Run the same scope with `--wait` in place of `--dry-run`. The runner tracks jobs and receipts by pipeline. Caption preparation can proceed while WordPress jobs run.
- Resume polling with `python3 .agents/skills/xt-daily-workflow/scripts/batch_run.py resume daily/<date>/.story-autogen-batch.state.json`. Use the same API endpoint. A live pending job or an unresolved delivery blocks a duplicate submission.
- For `needs_verification`, check the backend job and WordPress before changing retry state. To save a verified post, use `batch_run.py reconcile <state-file> <story-id> <pipeline-id> --receipt <json-file>` with an actual WordPress `status` and `post_id` or `url`. Use `--confirmed-absent` only when checks confirm no pending job or existing post. Preserve draft and unknown statuses in reports.

If the API is unavailable before submitting, or the user requests agent translation, use the installed `story-wordpress` skill for the authorized destinations. Consult the day's state and receipts first. If a prior API job or uncertain delivery could target the same site, resolve it before fallback. Map the destination explicitly if the local app and standalone skill use different IDs or names.

Follow the standalone skill's translation and review instructions. Use the local image at `daily/<date>/<image_source>` when present. Record each resulting `post_id`, `url`, actual `status`, pipeline name and language immediately in the article's `published` mapping. Keep the existing language key for the first destination and use `pipeline:<id>` with `language_code` for additional destinations when the API ID is known. Leave the API `pipeline_id` unset if it could not be verified. For publish exit 4, record `status: needs_verification` for that destination and inspect WordPress before any retry. Preserve other articles and receipts when saving.

## Prepare the captions and console

- Fill the missing pairs from `--missing-captions` at `daily/<date>/captions_i18n/<article-id>/<lang>.txt`. Reuse existing translations that match the source. If the source already uses the target language, copy it verbatim.
- Localize names, locations and style for the audience while preserving every story detail and the ending. Translate the full hook at the start and use ordinary sentence casing for the target language.
- When translating the caption and WordPress body of the same story, share the per-language names, terms and forms of address. Where the host supports delegation, 3–4 languages can share a pass for short inputs. Reduce the group when working with long input or output.
- Run `python3 build_html.py --date <date>`. Report the paths to `schedule.md` and `posting.html`, unresolved WordPress deliveries, and any remaining caption pairs. The console disables caption copying for missing translations. The user handles Facebook sign-in and posting.
