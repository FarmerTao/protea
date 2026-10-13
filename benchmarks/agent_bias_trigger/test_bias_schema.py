"""Bias tool schema must expose the same domain as the sampler validator."""
import pytest
from pydantic import ValidationError
from protein_memory.memory.design_bias import AA, PositionBias

@pytest.mark.parametrize('weights', [{'X': 1.0}, {'A': 1.5}, {},
    {'A': 1.0, 'C': 1.0, 'D': 1.0, 'E': 1.0}])
def test_invalid_bias_rejected_by_schema(weights):
    with pytest.raises(ValidationError):
        PositionBias(chain='A', position=1, weights=weights)

def test_sampler_domain_visible_to_agent():
    for residue in AA:
        for weight in (0.5, 1.0, 2.0):
            PositionBias(chain='A', position=1, weights={residue: weight})
    schema = PositionBias.model_json_schema()['properties']['weights']
    assert set(schema['propertyNames']['enum']) == set(AA)
    assert schema['additionalProperties']['enum'] == [0.5, 1.0, 2.0]
    assert schema['minProperties'] == 1 and schema['maxProperties'] == 3
