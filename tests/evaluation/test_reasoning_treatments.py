from __future__ import annotations

from hikari.backends.mock import MockReasoningBackend
from hikari.evaluation.reasoning import ReasoningTreatmentExecutor


def test_reasoning_treatment_executor_uses_bounded_evidence_only_request() -> None:
    seen = []

    def response(request):  # type: ignore[no-untyped-def]
        seen.append(request)
        return {
            "records": [
                {
                    "station": "s-1",
                    "value": 12.0,
                    "evidence_fragment_ids": ["fragment-1"],
                    "supported": True,
                }
            ],
            "abstention_keys": [["s-2"]],
        }

    output = ReasoningTreatmentExecutor(MockReasoningBackend(response))(
        {
            "treatment": "t1_schema_only",
            "task": {"objective": "Extract synthetic temperature."},
            "evidence": [
                {"fragment_id": "fragment-1", "content": "Station s-1: 12 C."}
            ],
            "output_schema": {
                "type": "object",
                "properties": {
                    "station": {"type": "string"},
                    "value": {"type": "number"},
                    "evidence_fragment_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "supported": {"type": "boolean"},
                },
                "required": [
                    "station",
                    "value",
                    "evidence_fragment_ids",
                    "supported",
                ],
                "additionalProperties": False,
            },
            "budget": {"max_reasoning_calls": 1, "max_tool_calls": 0},
        }
    )

    assert output.records[0]["station"] == "s-1"
    assert output.abstention_keys == (("s-2",),)
    assert output.reasoning_calls == 1
    assert seen[0].available_tools == ()
    assert seen[0].budget.max_reasoning_calls == 1
    assert "reference" not in str(seen[0].context).lower()
