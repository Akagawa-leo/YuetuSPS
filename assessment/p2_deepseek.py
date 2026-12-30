"""Opt-in official DeepSeek transport for P2 structured review.

The key comes only from an environment variable. The endpoint is fixed to the
official HTTPS API; request payloads are the same strictly structured review
payloads passed to the local Ollama adapter.
"""

from __future__ import annotations

import http.client
import json
import os

from .p2_review import (
    MAX_RESPONSE_BYTES,
    ModelResponseError,
    ModelTimeoutError,
    ModelTransportError,
)

DEEPSEEK_HOST = "api.deepseek.com"
DEEPSEEK_PATH = "/v1/chat/completions"
DEEPSEEK_MODELS = ("deepseek-flash", "deepseek-v4-pro")
DEFAULT_DEEPSEEK_MODEL = "deepseek-flash"
DEFAULT_KEY_ENV = "DEEPSEEK_API_KEY"


class DeepSeekModel:
    def __init__(
        self,
        *,
        model: str = DEFAULT_DEEPSEEK_MODEL,
        timeout: float = 90.0,
        api_key_env: str = DEFAULT_KEY_ENV,
        env=None,
    ):
        if model not in DEEPSEEK_MODELS:
            raise ValueError("unsupported DeepSeek model")
        if not 0 < float(timeout) <= 600:
            raise ValueError("invalid DeepSeek timeout")
        self.model = model
        self.model_name = model
        self.timeout = float(timeout)
        self.api_key_env = api_key_env
        self._env = env

    def _api_key(self) -> str:
        env = os.environ if self._env is None else self._env
        key = str(env.get(self.api_key_env, "")).strip()
        if not key or any(ord(c) <= 32 or ord(c) >= 127 for c in key):
            raise ModelTransportError("deepseek_api_key_missing_or_invalid")
        return key

    def __call__(self, stage: str, payload: dict) -> dict:
        key = self._api_key()
        body = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Follow the instructions in the user message and return one strict JSON "
                        "object only. No markdown. Use the specified keys exactly; cite only "
                        "supplied IDs; preserve hard constraints and mandatory items."
                    ),
                },
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "stream": False,
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "temperature": 0,
            "max_tokens": 8192,
        }
        connection = http.client.HTTPSConnection(DEEPSEEK_HOST, timeout=self.timeout)
        try:
            connection.request(
                "POST",
                DEEPSEEK_PATH,
                body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + key,
                },
            )
            response = connection.getresponse()
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if response.status != 200:
                raise ModelTransportError("deepseek_http_status:" + str(response.status))
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ModelResponseError("oversized_model_response")
            envelope = json.loads(raw.decode("utf-8"))
            message = envelope["choices"][0]["message"]
            content = message["content"]
            if not isinstance(content, str):
                raise ModelResponseError("invalid_deepseek_message")
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ModelResponseError("model_output_not_object")
            return parsed
        except (ModelTimeoutError, ModelTransportError, ModelResponseError):
            raise
        except (TimeoutError, OSError) as exc:
            if isinstance(exc, (TimeoutError,)):
                raise ModelTimeoutError("deepseek_timeout") from exc
            raise ModelTransportError("deepseek_unavailable") from exc
        except http.client.HTTPException as exc:
            raise ModelTransportError("deepseek_http_error") from exc
        except (ValueError, KeyError, IndexError, TypeError, UnicodeDecodeError) as exc:
            raise ModelResponseError("deepseek_invalid_response") from exc
        finally:
            connection.close()
