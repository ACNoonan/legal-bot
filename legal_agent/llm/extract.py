"""Generic tool-call helper for Pydantic-validated structured extraction.

Pattern: define a Pydantic model for each item; the helper wraps it as a
``record_items`` tool that takes a list, forces the model to call it exactly
once, and validates the result. Validation failures are fed back as a
``tool_result`` with ``is_error=True`` for up to ``max_retries`` attempts.
"""

from __future__ import annotations

from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class ExtractionError(RuntimeError):
    """Raised when the model fails to produce valid output after retries."""


def extract_list(
    client: anthropic.Anthropic,
    item_model: type[T],
    *,
    model: str,
    system: str,
    user_content: list[dict[str, Any]],
    tool_name: str = "record_items",
    tool_description: str | None = None,
    max_tokens: int = 4096,
    max_retries: int = 2,
) -> tuple[list[T], Any]:
    """Run an LLM extraction that returns a validated list of Pydantic items.

    Returns ``(validated_items, response.usage)``. The model is forced to call
    the tool exactly once with all items. Empty list is allowed.
    """
    list_schema = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": item_model.model_json_schema(),
            }
        },
        "required": ["items"],
    }
    tool = {
        "name": tool_name,
        "description": (
            tool_description
            or f"Record all {item_model.__name__} items extracted from the source. "
            "Pass an empty list if there are none."
        ),
        "input_schema": list_schema,
    }

    history: list[dict[str, Any]] = [{"role": "user", "content": user_content}]
    last_error: Exception | None = None
    last_usage: Any = None

    for attempt in range(max_retries + 1):
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            tools=[tool],
            tool_choice={"type": "tool", "name": tool_name},
            messages=history,
        )
        last_usage = getattr(response, "usage", None)

        tool_use_block = None
        for block in response.content:
            if (
                getattr(block, "type", None) == "tool_use"
                and getattr(block, "name", None) == tool_name
            ):
                tool_use_block = block
                break
        if tool_use_block is None:
            raise ExtractionError(
                f"model did not call tool {tool_name!r}; "
                f"stop_reason={getattr(response, 'stop_reason', '?')}"
            )

        raw_items = tool_use_block.input.get("items", [])
        try:
            validated = [item_model.model_validate(it) for it in raw_items]
            return validated, last_usage
        except ValidationError as e:
            last_error = e
            if attempt >= max_retries:
                break
            # Feed the validation error back as a tool_result error so the
            # model can correct itself on the next turn.
            history.append({"role": "assistant", "content": response.content})
            history.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": tool_use_block.id,
                            "is_error": True,
                            "content": (
                                f"Your tool input failed schema validation:\n\n{e}\n\n"
                                "Call the tool again with corrected input."
                            ),
                        }
                    ],
                }
            )

    raise ExtractionError(
        f"validation failed after {max_retries + 1} attempt(s): {last_error}"
    ) from last_error
