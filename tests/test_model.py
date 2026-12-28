"""Test the access to the language models."""

import probatio
import pytest

from custom_components.deep_research.errors import ModelError
from custom_components.deep_research.model import LanguageModel
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from . import RESEARCH_MODEL, FakeModels

SCHEMA = probatio.Schema({probatio.Required("answered"): bool})


@pytest.fixture
def model(hass: HomeAssistant) -> LanguageModel:
    """Return a language model."""
    return LanguageModel(hass, RESEARCH_MODEL)


async def test_structured_answer(model: LanguageModel, models: FakeModels) -> None:
    """Test a model that supports structured answers."""
    models.answers["assess"] = {"answered": True}
    assert await model.async_generate("assess", "Judge", SCHEMA) == {"answered": True}
    assert models.calls[0].structure is SCHEMA
    assert models.calls[0].instructions == "Judge"
    assert model.calls == 1


@pytest.mark.parametrize(
    "failure",
    [
        HomeAssistantError("not supported"),
        TimeoutError(),
        {"answered": "maybe"},
        "I cannot do that.",
        '{"answered": tru',
    ],
)
async def test_model_without_structured_answers(
    model: LanguageModel, models: FakeModels, failure: object
) -> None:
    """Test a model that needs the format in the instructions."""
    models.answers["assess"] = (failure, 'Sure:\n```json\n{"answered": false}\n```')
    assert await model.async_generate("assess", "Judge", SCHEMA) == {"answered": False}
    assert models.calls[1].structure is None
    assert "JSON schema" in models.calls[1].instructions
    assert "The previous attempt failed" in models.calls[1].instructions

    assert await model.async_generate("assess", "Judge", SCHEMA) == {"answered": False}
    assert models.calls[2].structure is None


async def test_text(model: LanguageModel, models: FakeModels) -> None:
    """Test writing a text, also when the first answer is empty."""
    models.answers["section"] = (" ", " A text. ")
    assert await model.async_write("section", "Write") == "A text."
    assert "The answer is empty" in models.calls[1].instructions


async def test_permanent_failure(model: LanguageModel, models: FakeModels) -> None:
    """Test a model that never answers."""
    models.answers["section"] = HomeAssistantError("overloaded")
    with pytest.raises(ModelError) as error:
        await model.async_write("section", "Write")
    assert error.value.translation_key == "model_failed"
    assert error.value.translation_placeholders == {
        "entity_id": RESEARCH_MODEL,
        "error": "overloaded",
    }
    assert len(models.calls) == 4


async def test_missing_model(model: LanguageModel, models: FakeModels) -> None:
    """Test that a model that does not exist is asked only once."""
    models.answers["section"] = ServiceValidationError("not found")
    with pytest.raises(ModelError) as error:
        await model.async_write("section", "Write")
    assert error.value.translation_key == "model_missing"
    assert len(models.calls) == 1
