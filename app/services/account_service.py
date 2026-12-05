from app.domain.translation_settings import normalize_account_character_limit
import threading
import requests
from requests.auth import HTTPBasicAuth
from sqlalchemy.orm import Session

from app.db import models
from app.integrations.ai.quota import AIAccountSnapshot, normalize_concurrency, quota_identity
from app.integrations.ai.scheduler import ai_request_scheduler


SUPPORTED_ACCOUNT_TYPES = {"wp", "fb", "ai", "tg"}
DEFAULT_AI_BASE_URL = "http://localhost:20128/v1"
_account_write_lock = threading.RLock()


def register_account_quota(account):
    if account.type != "ai":
        ai_request_scheduler.unregister(account.id)
        return
    snapshot = AIAccountSnapshot.from_account(account)
    config = snapshot.config
    key = quota_identity(config.get("base_url") or DEFAULT_AI_BASE_URL, config.get("api_key"))
    ai_request_scheduler.register(key, account.id, normalize_concurrency(config.get("max_concurrency")), snapshot)


class AccountService:
    def __init__(self, db: Session):
        self.db = db

    def load_ai_quotas(self):
        for account in self.db.query(models.Account).filter_by(type="ai"):
            register_account_quota(account)

    def list_accounts(self):
        return (
            self.db.query(models.Account)
            .filter(models.Account.type.in_(SUPPORTED_ACCOUNT_TYPES))
            .all()
        )

    def get_account(self, account_id: str):
        return self.db.query(models.Account).filter(models.Account.id == account_id).first()

    def create_account(self, account_data):
        if account_data.type not in SUPPORTED_ACCOUNT_TYPES:
            raise ValueError(f"Unsupported account type: {account_data.type}")
        if account_data.type == "ai":
            account_data.config = normalize_account_character_limit(account_data.config)
            account_data.config["max_concurrency"] = normalize_concurrency(account_data.config.get("max_concurrency"))
        account = models.Account(
            name=account_data.name,
            type=account_data.type,
            config=account_data.config,
        )
        self.db.add(account)
        self.db.commit()
        self.db.refresh(account)
        register_account_quota(account)
        return account

    def update_account(self, account_id: str, account_data):
        with _account_write_lock:
            return self._update_account_locked(account_id, account_data)

    def _update_account_locked(self, account_id: str, account_data):
        if account_data.type not in SUPPORTED_ACCOUNT_TYPES:
            raise ValueError(f"Unsupported account type: {account_data.type}")
        account = self.get_account(account_id)
        if not account:
            return None

        account.name = account_data.name
        account.type = account_data.type
        if account_data.type == "ai":
            account_data.config = normalize_account_character_limit(account_data.config)
            account_data.config["max_concurrency"] = normalize_concurrency(account_data.config.get("max_concurrency"))
        account.config = account_data.config
        self.db.commit()
        self.db.refresh(account)
        register_account_quota(account)
        return account

    def delete_account(self, account_id: str) -> bool:
        with _account_write_lock:
            return self._delete_account_locked(account_id)

    def _delete_account_locked(self, account_id: str) -> bool:
        account = self.get_account(account_id)
        if not account:
            return False

        referenced_by = [
            pipeline.name for pipeline in self.db.query(models.Pipeline).all()
            if account_id in (pipeline.step_accounts or {}).values()
        ]
        if referenced_by:
            raise ValueError(f"Account is used by a pipeline: {referenced_by[0]}")

        if account.type == "wp":
            active_draft = self.db.query(models.ContentDraft.id).filter(
                models.ContentDraft.wp_account_id == account_id,
                models.ContentDraft.state.notin_(("wordpress_created", "publish_failed")),
            ).first()
            if active_draft:
                raise ValueError("WordPress account is used by an unpublished draft")

        owner = account.id
        self.db.delete(account)
        self.db.commit()
        ai_request_scheduler.unregister(owner)
        return True

    def resolve_test_payload(self, test_data: dict):
        account_id = test_data.get("id")
        account_type = test_data.get("type")
        config = test_data.get("config")

        if account_id and not account_type:
            account = self.get_account(account_id)
            if not account:
                return None, None, "not_found"
            account_type = account.type
            config = account.config

        if not account_type or config is None:
            return None, None, "missing"

        return account_type, config, None


def perform_connection_test(account_type: str, config: dict):
    try:
        if account_type == "wp":
            url = f"{config.get('url', '').rstrip('/')}/wp-json/wp/v2/users/me"
            wp_password = config.get("password") or config.get("app_password")
            auth = HTTPBasicAuth(config.get("username"), wp_password)
            resp = requests.get(url, auth=auth, timeout=10)
            resp.raise_for_status()
        elif account_type == "fb":
            page_id = config.get("page_id")
            access_token = config.get("access_token")
            graph_version = config.get("graph_version", "v23.0")
            url = f"https://graph.facebook.com/{graph_version}/{page_id}"
            params = {"access_token": access_token}
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
        elif account_type == "ai":
            base_url = config.get("base_url", "http://localhost:20128/v1").rstrip("/")
            url = f"{base_url}/models"
            headers = {"ngrok-skip-browser-warning": "true"}
            if config.get("api_key"):
                headers["Authorization"] = f"Bearer {config.get('api_key')}"
            resp = requests.get(url, headers=headers, timeout=10)
            resp.raise_for_status()
        elif account_type == "tg":
            bot_token = config.get("bot_token")
            url = f"https://api.telegram.org/bot{bot_token}/getMe"
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
        else:
            raise Exception(f"Unsupported account type: {account_type}")
        return True, "Credentials verified"
    except Exception as e:
        return False, str(e)


def fetch_ai_models(config: dict):
    base_url = (config.get("base_url") or DEFAULT_AI_BASE_URL).rstrip("/")

    headers = {"ngrok-skip-browser-warning": "true"}
    api_key = config.get("api_key")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    for attempt in range(2):
        try:
            resp = requests.get(f"{base_url}/models", headers=headers, timeout=15)
            break
        except (requests.Timeout, requests.ConnectionError):
            if attempt:
                raise
    resp.raise_for_status()
    payload = resp.json()
    models = payload.get("data")
    if not isinstance(models, list):
        raise ValueError("AI models response does not contain a data list")

    result = []
    seen = set()
    for model in models:
        if not isinstance(model, dict):
            continue
        model_id = model.get("id")
        if not isinstance(model_id, str) or not model_id.strip() or model_id in seen:
            continue
        seen.add(model_id)
        result.append(
            {
                "id": model_id,
                "name": model.get("name") or model_id,
                "owned_by": model.get("owned_by"),
                "context_length": model.get("context_length"),
                "type": model.get("type"),
            }
        )

    return result


def fetch_wp_categories(config: dict):
    url = config.get("url", "").rstrip("/")
    if not url:
        raise ValueError("WordPress URL is required")

    username = config.get("username")
    password = config.get("password") or config.get("app_password")
    api_url = f"{url}/wp-json/wp/v2/categories"
    params = {"per_page": 100}
    auth = HTTPBasicAuth(username, password) if username and password else None

    resp = requests.get(api_url, auth=auth, params=params, timeout=15)
    resp.raise_for_status()

    return [
        {
            "id": cat["id"],
            "name": cat["name"],
            "count": cat["count"],
        }
        for cat in resp.json()
    ]
