"""시스템 프롬프트 상단 high 추론 오버라이드 검증."""
from __future__ import annotations

from server.app import agent_edit, generation, muse_edit, prompt


def test_reasoning_override_prefixed_on_all_system_prompts():
    override = prompt.REASONING_OVERRIDE
    assert override.startswith("[System Override:")
    assert "low" in override and "HIGH" in override
    assert prompt.SYSTEM.startswith(override)
    assert muse_edit.MUSE_EDIT_SYSTEM.startswith(override)
    assert agent_edit.AGENT_INSTRUCTIONS.startswith(override)
    # 기존 페르소나는 그대로 뒤에 남아 있어야 한다.
    assert "시니어 프론트엔드 엔지니어" in prompt.SYSTEM
    assert "부분수정" in muse_edit.MUSE_EDIT_SYSTEM
    assert "부분수정" in agent_edit.AGENT_INSTRUCTIONS


def test_responses_body_uses_override_in_instructions():
    body = generation._responses_body("gpt-6.3-astra", "앱 만들어줘", None, None)
    assert body["instructions"].startswith(prompt.REASONING_OVERRIDE)
