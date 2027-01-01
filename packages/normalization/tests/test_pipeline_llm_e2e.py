from opencareerbazaar_llm_gateway import DeterministicFakeCompletionClient

from opencareerbazaar_normalization.config import FieldMappingConfig
from opencareerbazaar_shared.enums import WfaPolicy
from opencareerbazaar_normalization.pipeline import NormalizationPipeline


def _cfg() -> FieldMappingConfig:
    return FieldMappingConfig.model_validate(
        {
            "fields": {
                "title": [{"strategy": "jsonpath", "path": "raw.title"}],
                "description_plain": [{"strategy": "html_to_text", "path": "raw.description_html"}],
                "work_from_anywhere_raw": [
                    {"strategy": "llm", "prompt_key": "normalization/work_from_anywhere"}
                ],
                "work_from_anywhere": [
                    {
                        "strategy": "enum_mapping",
                        "path": "extracted.work_from_anywhere_raw",
                        "mapping": {
                            "No it does not": "none",
                            "Yes unrestricted": "unlimited",
                            "Yes with restrictions": "capped",
                        },
                    }
                ],
            }
        }
    )


def _envelope() -> dict:
    return {
        "portal_id": "p",
        "external_id": "e",
        "canonical_url": "http://x/1",
        "content_hash": "sha256:abc",
        "raw": {
            "title": "Engineer",
            "description_html": "<p>Work from anywhere, fully remote.</p>",
        },
    }


def test_llm_chain_populates_work_from_anywhere():
    client = DeterministicFakeCompletionClient(
        default_response="Cannot tell",
        responses={"Work from anywhere": "Yes unrestricted"},
    )
    pipeline = NormalizationPipeline(
        normalizer_version="t", completion_client=client, completion_model="test-model"
    )
    nv = pipeline.run(envelope=_envelope(), config=_cfg())
    assert nv.work_from_anywhere is WfaPolicy.UNLIMITED


def test_llm_field_without_client_falls_through_no_crash():
    nv = NormalizationPipeline(normalizer_version="t").run(envelope=_envelope(), config=_cfg())
    assert nv.work_from_anywhere is None
    assert any(e.field == "work_from_anywhere_raw" for e in nv.extraction_errors)
