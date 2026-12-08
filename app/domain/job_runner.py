from app.domain.translation_settings import resolve_translation_chunk_size
from app.domain.workflow_runner import workflow_runner, admitted_account
from app.services.article_workflow_intake import account_queue_group
from app.db.models import Account
from app.services.ai_client_factory import create_ai_client
from app.domain.workflow_threads import run_workflow_blocking
import asyncio
import logging
from datetime import datetime
from sqlalchemy.orm import Session
from app.domain.settings_manager import SettingsManager
from app.db.models import Job, Pipeline
from app.domain.account_config_resolver import resolve_accounts_for_pipeline
from app.domain.story_orchestrator import StoryOrchestrator
from app.db.session import SessionLocal
from app.services.pattern_collection_service import PatternCollectionService
from app.services.job_retention_service import JobRetentionService

logger = logging.getLogger(__name__)

MAX_JOB_LOGS = 120


class JobRunner:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(JobRunner, cls).__new__(cls)
            cls._instance.active_jobs = {}
            cls._instance._run_lock = None
            cls._instance._run_lock_loop = None
        return cls._instance

    def _get_run_lock(self):
        loop = asyncio.get_running_loop()
        if self._run_lock is None or self._run_lock_loop is not loop:
            self._run_lock = asyncio.Semaphore(8)
            self._run_lock_loop = loop
        return self._run_lock

    async def start_pipeline_run(self, pipeline_id: str, db: Session, prompts_file: str = "prompts.txt", prompt: str = None):
        pipeline = db.query(Pipeline).filter(Pipeline.id == pipeline_id).first()
        if not pipeline:
            raise ValueError(f"Pipeline {pipeline_id} not found")
        # 1. Setup Job record
        input_text = prompt.strip() if isinstance(prompt, str) else None
        input_type = "url" if input_text and input_text.startswith("http") else "prompt" if input_text else None

        run_without_queue = pipeline.type == "crawl" and not (pipeline.language or "").strip()

        job = Job(
            pipeline_id=pipeline_id,
            input_text=input_text,
            input_type=input_type,
            status="running" if run_without_queue else "queued",
            start_time=datetime.utcnow(),
            progress=0,
            logs=[]
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        JobRetentionService(db).prune()
        job_id = job.id

        # 2. Resolve Accounts
        account_configs = resolve_accounts_for_pipeline(db, pipeline.step_accounts)
        app_config = SettingsManager().config
        ai_config = None
        if account_configs.get("ai"):
            ai_config = dict(account_configs["ai"])
            ai_config["account_id"] = (pipeline.step_accounts or {}).get("ai")
            ai_config["ai_request_timeout"] = app_config.get("ai_request_timeout", 300)
            ai_config["translation_chunk_size"] = resolve_translation_chunk_size(ai_config, app_config)
        wp_config = dict(account_configs.get("wp") or {})
        wp_config.pop("category_id", None)
        pipeline_settings = pipeline.settings if isinstance(pipeline.settings, dict) else {}
        wp_category_id = pipeline_settings.get("wp_category_id")
        if wp_category_id:
            wp_config["category_id"] = wp_category_id

        source_article_callback = None
        if app_config.get("auto_collect_patterns", False):
            ai_account_id = (pipeline.step_accounts or {}).get("ai")

            def source_article_callback(article_data):
                with SessionLocal() as pattern_db:
                    PatternCollectionService(pattern_db).collect(
                        article_data,
                        pipeline_id=pipeline_id,
                        parent_job_id=job_id,
                        ai_account_id=ai_account_id,
                    )

        # 3. Auto-detect disabled steps based on missing accounts
        disabled_steps = []
        if not account_configs.get("ai"):
            disabled_steps.extend(["ai_text_generation", "ai_image_generation"])
        if not wp_config:
            disabled_steps.append("wordpress_publish")
        if not account_configs.get("fb"):
            disabled_steps.append("facebook_publish")
        if not account_configs.get("tg"):
            disabled_steps.append("telegram_notify")

        # 4. Define progress_callback
        def progress_callback(step_index, step_name, step_progress, detail="", task_id=None):
            with SessionLocal() as update_db:
                db_job = update_db.query(Job).filter(Job.id == job_id).first()
                if db_job:
                    if db_job.status == "cancelled":
                        return
                    # Update global progress/step if it's not a multi-task run,
                    # or update based on the latest task update.
                    db_job.current_step = step_name
                    db_job.progress = step_progress

                    detail_text = str(detail or "")
                    detail_lower = detail_text.lower()
                    is_chunk_log = "chunk" in detail_lower and (
                        " start" in detail_lower or " done" in detail_lower
                    )
                    event = "failed" if "error" in step_name.lower() else "info"
                    should_log = (
                        event == "failed"
                        or step_progress == 100
                        or is_chunk_log
                        or (detail and detail != "working" and ("success" in detail_lower or "error" in detail_lower or "failed" in detail_lower))
                    )
                    if should_log:
                        logs = list(db_job.logs or [])
                        logs.append({
                            "timestamp": datetime.utcnow().isoformat(),
                            "task_id": task_id,
                            "step_index": step_index,
                            "step_name": step_name,
                            "progress": step_progress,
                            "detail": "Step completed" if detail == "working" and step_progress == 100 else detail,
                            "event": event
                        })
                        db_job.logs = logs[-MAX_JOB_LOGS:]
                    update_db.commit()

        # 4. Initialize StoryOrchestrator
        story_orchestrator = StoryOrchestrator(
            ai_config=ai_config,
            wp_config=wp_config or None,
            fb_config=account_configs.get("fb"),
            tg_config=account_configs.get("tg"),
            num_threads=1,
            language=pipeline.language,
            disabled_steps=disabled_steps,
            progress_callback=progress_callback,
            source_article_callback=source_article_callback,
        )

        if ai_config and prompt and (pipeline.type == "crawl" or prompt.startswith("http")) and not run_without_queue:
            group = account_queue_group(db.get(Account, ai_config["account_id"]))
            pipeline_type = pipeline.type

            async def translate():
                saved = admitted_account()
                if saved is None:
                    raise ValueError("AI account is unavailable")
                story_orchestrator.ai = create_ai_client(saved)
                story_orchestrator.ai.text_model = ai_config.get("text_model")
                story_orchestrator.ai.cancelled = lambda: self._is_job_cancelled(job_id)
                await self._execute_job_task(job_id, story_orchestrator, pipeline_type, prompts_file, prompt)

            job.current_step = "Waiting for AI account slot"
            db.commit()
            workflow_runner.start(job_id, translate, group=group)
            return job_id

        # 5. Run in background. Translated/AI jobs use the lock so only one pipeline
        # runs at a time; original repost jobs can run immediately because they skip AI.
        if run_without_queue:
            task = asyncio.create_task(
                self._run_job_task_unqueued(
                    job_id,
                    story_orchestrator,
                    pipeline.type,
                    prompts_file,
                    prompt,
                )
            )
        else:
            task = asyncio.create_task(
                self._run_job_task(
                    job_id,
                    story_orchestrator,
                    pipeline.type,
                    prompts_file,
                    prompt,
                )
            )
        self.active_jobs[job_id] = task

        return job_id

    async def _run_job_task_unqueued(
        self,
        job_id: str,
        story_orchestrator: StoryOrchestrator,
        pipeline_type: str,
        prompts_file: str,
        prompt: str = None,
    ):
        try:
            await self._execute_job_task(job_id, story_orchestrator, pipeline_type, prompts_file, prompt)
        except asyncio.CancelledError:
            self._mark_job_cancelled(job_id)
            raise
        finally:
            self.active_jobs.pop(job_id, None)

    async def _run_job_task(self, job_id: str, story_orchestrator: StoryOrchestrator, pipeline_type: str, prompts_file: str, prompt: str = None):
        try:
            async with self._get_run_lock():
                await self._execute_job_task(job_id, story_orchestrator, pipeline_type, prompts_file, prompt)
        except asyncio.CancelledError:
            self._mark_job_cancelled(job_id)
            raise
        finally:
            self.active_jobs.pop(job_id, None)

    async def _execute_job_task(self, job_id: str, story_orchestrator: StoryOrchestrator, pipeline_type: str, prompts_file: str, prompt: str = None):
        final_status = "success"
        try:
            with SessionLocal() as db:
                job = db.query(Job).filter(Job.id == job_id).first()
                if not job or job.status == "cancelled":
                    return
                if job:
                    job.status = "running"
                    job.current_step = "Starting"
                    db.commit()

            if prompt:
                # Quick run for a single prompt/url
                if pipeline_type == "crawl" or (isinstance(prompt, str) and prompt.startswith("http")):
                    result = await run_workflow_blocking(story_orchestrator.process_crawl, prompt)
                else:
                    result = await run_workflow_blocking(story_orchestrator.process_prompt, prompt)

                if self._is_job_cancelled(job_id):
                    return

                res_status = result.get("status", "info")
                if res_status == "error":
                    final_status = "failed"
                    self._add_log_event(job_id, "Failed", result.get("error") or f"Processed {pipeline_type} failed.", "failed")
                else:
                    self._add_log_event(job_id, "Completed", f"Processed {pipeline_type}: {prompt[:50]}...", res_status)
            else:
                # Full run from prompts file
                results = await run_workflow_blocking(story_orchestrator.run, prompts_file)

                if self._is_job_cancelled(job_id):
                    return

                # Check if all items failed
                if results and all(r.get("status") == "error" for r in results):
                    final_status = "failed"
                elif any(r.get("status") == "error" for r in results):
                    final_status = "partial_success"

                if final_status == "failed":
                    first_error = next((r.get("error") for r in results if r.get("status") == "error" and r.get("error")), "")
                    self._add_log_event(job_id, "Failed", first_error or f"Processed batch. {len(results)} items failed.", "failed")
                else:
                    self._add_log_event(job_id, "Completed", f"Processed batch. {len(results)} items handled.", final_status)

            with SessionLocal() as db:
                job = db.query(Job).filter(Job.id == job_id).first()
                if job and job.status != "cancelled":
                    job.status = final_status
                    job.progress = 100
                    job.end_time = datetime.utcnow()
                    db.commit()
                    JobRetentionService(db).prune()
        except Exception as e:
            logger.exception(f"Job {job_id} failed")
            self._add_log_event(job_id, "Critical Error", str(e), "failed")
            with SessionLocal() as db:
                job = db.query(Job).filter(Job.id == job_id).first()
                if job and job.status != "cancelled":
                    job.status = "failed"
                    job.end_time = datetime.utcnow()
                    db.commit()
                    JobRetentionService(db).prune()

    async def cancel_job(self, job_id: str):
        with SessionLocal() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                return None
            if job.status not in ("queued", "running"):
                return {"status": "not_cancelled", "current_status": job.status}

        grouped = await workflow_runner.cancel(job_id)
        if grouped:
            return grouped
        task = self.active_jobs.get(job_id)
        self._mark_job_cancelled(job_id)
        if task and not task.done():
            task.cancel()

        return {"status": "cancelled"}

    def _mark_job_cancelled(self, job_id: str):
        with SessionLocal() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            if job and job.status in ("queued", "running"):
                logs = list(job.logs or [])
                logs.append({
                    "timestamp": datetime.utcnow().isoformat(),
                    "step_name": "Cancelled",
                    "detail": "Job was cancelled by user.",
                    "event": "cancelled"
                })
                job.logs = logs[-MAX_JOB_LOGS:]
                job.status = "cancelled"
                job.current_step = "Cancelled"
                job.end_time = datetime.utcnow()
                db.commit()
                JobRetentionService(db).prune()

    def _is_job_cancelled(self, job_id: str):
        with SessionLocal() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            return bool(job and job.status == "cancelled")

    def _add_log_event(self, job_id: str, event_name: str, detail: str, status: str = "info"):
        with SessionLocal() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            if job and (job.status != "cancelled" or status == "cancelled"):
                logs = list(job.logs or [])
                logs.append({
                    "timestamp": datetime.utcnow().isoformat(),
                    "step_name": event_name,
                    "detail": detail,
                    "event": status
                })
                job.logs = logs[-MAX_JOB_LOGS:]
                db.commit()

job_runner = JobRunner()
