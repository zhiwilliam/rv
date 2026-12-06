from pathlib import Path

from rv_llm import LLMClient, MockLLMClient
import pytest


def test_mock_llm_role_routing():
    c = MockLLMClient({"planner": "P", "web_vl": "W"})
    assert c.chat("planner", [{"role": "user", "content": "x"}]).content == "P"
    assert c.chat("web_vl", [{"role": "user", "content": "x"}]).content == "W"


def test_cloud_vision_blocked(tmp_path: Path):
    cfg = {
        "roles": {"web_vl": {"provider": "openai_compatible", "model": "x", "temperature": 0.1}},
        "providers": {
            "openai_compatible": {
                "kind": "openai_compatible",
                "base_url": "http://127.0.0.1:9/v1",
                "api_key_env": None,
            }
        },
        "policy": {"allow_cloud_vision": False},
    }
    client = LLMClient(cfg)
    with pytest.raises(Exception):
        client.chat("web_vl", [{"role": "user", "content": "see"}], images_b64=["aaa"])


def test_load_yaml():
    root = Path(__file__).resolve().parents[2]
    client = LLMClient.from_yaml(root / "config" / "llm.yaml")
    assert "planner" in client.config["roles"]
    assert "ollama" in client.config["providers"]
