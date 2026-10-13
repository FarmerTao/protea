from protein_memory.judgment import LayaJudgment

judge = LayaJudgment(base_url="http://127.0.0.1:8093", timeout=20)
reply = judge.judge(
    "historical_case_transfer",
    {"target": "synthetic", "selected_input_id": "new",
     "historical_consumed_parent": "source",
     "historical_fact": "Source edit evidence cannot establish transfer to an unrelated new input."},
    {"decision": {"type": "choice",
                  "criteria": {"applicable": "clear", "not_applicable": "mismatch",
                               "uncertain": "insufficient"},
                  "instructions": "Use uncertain unless prerequisites are demonstrated."}},
)
print({key: reply.get(key) for key in
       ("provider", "status", "context_complete", "fallback", "http_status", "error_code")})
print("decision", reply.get("answers", {}).get("decision", {}).get("choice"))
