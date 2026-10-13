"""A no-tool, one-response session for the paired-action protocol."""
import inspect
import json
from pathlib import Path


def normalize_design(value):
    """Only discard metadata seen in H13; never resolve conflicting actions."""
    if not isinstance(value, dict):
        raise ValueError('Design response must be an object')
    cleaned = dict(value)
    removed = {}
    for key in ('action', 'action_id_repeat'):
        if key in cleaned:
            if cleaned[key] != cleaned.get('action_id'):
                raise ValueError('Conflicting duplicate action: ' + key)
            removed[key] = cleaned.pop(key)
    inert = {'additionalProperties': False, 'unsupported_claims': None,
             'applied_learned_skill_ids': []}
    for key, expected in inert.items():
        if key in cleaned:
            if cleaned[key] != expected or type(cleaned[key]) is not type(expected):
                raise ValueError('Nonempty or invalid metadata: ' + key)
            removed[key] = cleaned.pop(key)
    for key in ('reason_summary', 'reason_metric_disclaimer'):
        if key in cleaned:
            if not isinstance(cleaned[key], str):
                raise ValueError('Invalid reason metadata: ' + key)
            removed[key] = cleaned.pop(key)
    return cleaned, removed


class TaskStructuredSession:
    def __init__(self, provider, model, folder):
        self.provider, self.model, self.folder = provider, model, Path(folder)

    async def run(self, profile, prompt, *, tool_context=None, output_validator=None):
        from .core import DesignDecision,DreamResponse,Recommendation,GroundedLesson,InferenceConfiguration
        schema = profile.output_schema
        displayed_schema=schema.model_json_schema()
        if schema is DreamResponse:
            displayed_schema['$defs']={'Recommendation':Recommendation.model_json_schema(),
                                       'GroundedLesson':GroundedLesson.model_json_schema(),'InferenceConfiguration':InferenceConfiguration.model_json_schema()}
            displayed_schema['properties']['recommendations']['items']={'$ref':'#/$defs/Recommendation'}
            displayed_schema['properties']['lessons']['items']={'$ref':'#/$defs/GroundedLesson'}
        system = (profile.system_prompt + '\nReturn a single JSON object matching this schema. '
                  'No additional fields, markdown, skills or tools.\n'
                  + json.dumps(displayed_schema))
        response = await self.provider.chat_with_retry(
            messages=[{'role': 'system', 'content': system}, {'role': 'user', 'content': prompt}],
            tools=None, model=self.model, max_tokens=min(profile.max_tokens,8000), reasoning_effort='off')
        if response.finish_reason == 'length' or getattr(response, 'truncated', False):
            raise ValueError('Output truncated; no expansion or resubmission')
        if response.finish_reason == 'error':
            raise RuntimeError(response.content or 'Provider failure')
        if getattr(response, 'tool_calls', None):
            raise ValueError('Unexpected tool call in task-only session')
        value = json.loads(response.content or '')
        if schema is DesignDecision:
            value, removed = normalize_design(value)
            if removed:
                self.folder.mkdir(parents=True, exist_ok=True)
                with (self.folder / 'output-normalizations.jsonl').open('a') as stream:
                    stream.write(json.dumps({'pair_id': json.loads(prompt).get('pair_id'),
                                             'removed': removed, 'normalized': value}) + '\n')
        validated = schema.model_validate(value)
        if output_validator:
            output_validator(validated)
        return validated

    async def close(self):
        provider = getattr(self.provider, 'unwrapped', self.provider)
        close = getattr(provider, 'aclose', None) or getattr(provider, 'close', None)
        if callable(close):
            result = close()
            if inspect.isawaitable(result):
                await result
