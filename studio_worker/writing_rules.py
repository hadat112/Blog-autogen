"""Shared upfront creative requirements; independent QA keeps its own context."""
from studio_worker.prompts import (
    HOOK_CANDIDATE_RULES,
    HOOK_WRITING_RULES,
    STORY_LOCALE_RULES,
)

ENGLISH_STORY_LOCALE = {'language': 'English', 'country': 'United States', 'currency': 'USD'}

__all__ = [
    'ENGLISH_STORY_LOCALE',
    'HOOK_WRITING_RULES',
    'HOOK_CANDIDATE_RULES',
    'STORY_LOCALE_RULES',
]
