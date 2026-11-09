# Dream model transport

All Dream phases use the vendored EverAlgo `LLMClient.achat` contract. Proposal
extraction still uses `AgentSkillExtractor`; replay, selection and evidence audit
use that same client directly. Dream no longer constructs a Harness provider or
imports LiteLLM for model calls. Other host-driven extraction paths are unchanged.

The default implementation is `protea.llm.openai_compat.OpenAICompatClient`.
Configure it independently of the Harness model configuration:

```json
{
  "model": "deepseek-chat",
  "base_url": "https://api.deepseek.com/v1/",
  "api_key_env": "DREAM_API_KEY",
  "response_format_mode": "json_object",
  "timeout": 240
}
```

This is an example, not a deployed model selection. Use the exact provider model
identifier and endpoint intended for the next experiment; do not use LiteLLM
routing prefixes. Keep the key in the named environment variable, not this file.
No credential or endpoint is silently inferred from Harness configuration.

Set `PROTEA_DREAM_LLM_CONFIG=/absolute/path/dream-llm.json`, or pass
`--llm-config /absolute/path/dream-llm.json` to the Dream worker. The existing
worker `--config` still supplies Harness task/queue identity settings; it no longer
selects the model provider. Model configuration is checked before claiming jobs.
Both `json_object` and `prompt_only` are supported; the prompt carries the phase
schema and returned data still undergoes domain validation.

Transport retries and automatic invalid-reply retries are both zero. Timeout,
HTTP errors, refusal, truncation and malformed completion propagate. Explicit
correction of a completed, domain-invalid result remains a separately recorded
algorithm action, not a retry of an unknown paid request.

`provider.jsonl` preserves logical requests/responses plus `http_request` and
`http_response` events. HTTP response events retain provider usage, actual model
and completion metadata. Authorization headers are not recorded. Count usage
from HTTP response events only, not logical responses; unknown usage or actual
billing remains unknown. Existing cost collectors must recognize these new event
names rather than treating missing old events as zero cost.

Each NativeAgent owns its client and event loop. `close()` releases the HTTP pool,
cancels/drains background tasks, and only then closes the loop. Worker outcomes
are saved before cleanup, and cleanup errors are written to `cleanup-error.json`
without discarding the saved result or retrying it.

Running experiments keep their frozen implementation. This change introduces no
paid calls and is not automatically deployed into an existing experiment.
