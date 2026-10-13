"""Local Laya server with a fail-closed check against silent token truncation.

Encoding helpers target Laya Git revision 84ca724 (version metadata 0.3.18). No weights are loaded at import.
"""

import os


def check_context(agent, state, questions):
    """Compare actual encoding with uncapped encoding before any model forward."""
    ids = list(questions)
    for key in ids:
        agent._check_question(key, questions[key])
    internal = {key: agent._to_internal(questions[key]) for key in ids}
    actual = agent._encode_state(state, ids, internal)
    complete = agent._encode_state(state, ids, internal, max_len=100_000, head_max_len=100_000)
    if actual != complete:
        raise ValueError("Laya context budget exceeded: evidence or instructions would be truncated")


class CompleteContextRouter:
    def __init__(self, router):
        self.router = router

    @property
    def loaded(self):
        return self.router.loaded

    def predict(self, state, questions, *, model=None):
        decision = self.router.route(state, questions, model=model)
        agent = self.router.load(decision.model)
        check_context(agent, state, questions)
        result = self.router.predict(state, questions, model=decision.model)
        result["context_complete"] = True
        return result


def main():
    # These defaults apply only to this dedicated, local inference process.
    os.environ.setdefault("LAYA_HOST", "127.0.0.1")
    os.environ.setdefault("LAYA_PORT", "8092")
    os.environ.setdefault("LAYA_MODELS", "multilingual")
    os.environ.setdefault("LAYA_THREADS", "4")
    import uvicorn
    from laya.serve import _apply_thread_limit, _resolve_port, build_router, create_app

    local_dir = os.getenv("LAYA_MULTILINGUAL_DIR")
    if local_dir:
        from laya import Router

        _apply_thread_limit()
        router = Router(models={"multilingual": local_dir}, device=os.getenv("LAYA_DEVICE"))
        router.preload([name.strip() for name in os.environ["LAYA_MODELS"].split(",") if name.strip()])
    else:
        router = build_router()
    app = create_app(CompleteContextRouter(router))
    uvicorn.run(app, host=os.environ["LAYA_HOST"], port=_resolve_port(), log_level="info")


if __name__ == "__main__":
    main()
