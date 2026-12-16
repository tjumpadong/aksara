import json
from enum import StrEnum

from aksara.interfaces.llm import FinishReason, LLMRequest, LLMResponse


class MockLLMMode(StrEnum):
    GROUNDED = "grounded"
    ABSTAIN = "abstain"
    UNCITED = "uncited"


def _json_response(
    *,
    disposition: str,
    answer: str,
    claims: list[dict[str, object]],
    abstention_message: str,
) -> str:
    return json.dumps(
        {
            "disposition": disposition,
            "answer": answer,
            "claims": claims,
            "abstention_message": abstention_message,
        },
        ensure_ascii=False,
    )


class MockLLMProvider:
    def __init__(
        self,
        *,
        mode: MockLLMMode = MockLLMMode.GROUNDED,
        response_text: str | None = None,
        model_id: str = "fake-chat-v1",
        fail_with: Exception | None = None,
    ) -> None:
        self._mode = mode
        self._response_text = response_text
        self._model_id = model_id
        self._fail_with = fail_with
        self.requests: list[LLMRequest] = []

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._fail_with is not None:
            raise self._fail_with
        if self._response_text is not None:
            text = self._response_text
        elif self._mode is MockLLMMode.ABSTAIN:
            text = _json_response(
                disposition="abstained",
                answer="",
                claims=[],
                abstention_message="Insufficient evidence to answer this question.",
            )
        elif self._mode is MockLLMMode.UNCITED:
            text = _json_response(
                disposition="answered",
                answer="An answer without supporting citations.",
                claims=[],
                abstention_message="",
            )
        else:
            text = _json_response(
                disposition="answered",
                answer="Grounded response based on the provided evidence [C1].",
                claims=[
                    {
                        "claim": "Grounded response based on the provided evidence",
                        "citation_ids": ["C1"],
                    }
                ],
                abstention_message="",
            )
        input_tokens = sum(len(message.content.split()) for message in request.messages)
        return LLMResponse(
            text=text,
            model_id=self._model_id,
            input_tokens=input_tokens,
            output_tokens=max(1, len(text.split())),
            finish_reason=FinishReason.STOP,
        )
