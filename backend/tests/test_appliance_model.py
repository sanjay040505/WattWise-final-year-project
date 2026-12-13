
from unittest.mock import Mock

import pytest

from app.ml.models.appliance_model import ApplianceModel


def test_lighting_manual_wattage_overrides_refit_model(tmp_path):
    """
    Even if a trained REFIT model exists for lighting,
    manually entered wattage must take priority.
    """

    model = ApplianceModel(model_dir=tmp_path)

    # Fake REFIT model deliberately returns a different prediction.
    fake_refit_model = Mock()
    fake_refit_model.predict.return_value = [5.0]

    model.models["lighting"] = fake_refit_model

    result = model.estimate_kwh(
        category="lighting",
        hours_per_day=5,
        specs={"wattage": 12},
    )

    # 12 W × 5 hours / 1000 = 0.06 kWh
    assert result == pytest.approx(0.06)

    # REFIT must not be called for lighting.
    fake_refit_model.predict.assert_not_called()


def test_lighting_uses_default_wattage_without_refit_model(tmp_path):
    model = ApplianceModel(model_dir=tmp_path)

    result = model.estimate_kwh(
        category="lighting",
        hours_per_day=5,
        specs={},
    )

    # Default 9 W × 5 hours / 1000 = 0.045 kWh
    assert result == pytest.approx(0.045)


def test_lighting_quantity_can_be_applied_to_estimated_energy(tmp_path):
    model = ApplianceModel(model_dir=tmp_path)

    per_light_energy = model.estimate_kwh(
        category="lighting",
        hours_per_day=8,
        specs={"wattage": 12},
    )

    quantity = 5
    total_energy = per_light_energy * quantity

    # 12 W × 8 hours × 5 lights / 1000 = 0.48 kWh
    assert total_energy == pytest.approx(0.48)


def test_different_lighting_configurations_are_independent(tmp_path):
    model = ApplianceModel(model_dir=tmp_path)

    bulb_energy = model.estimate_kwh(
        category="lighting",
        hours_per_day=8,
        specs={"wattage": 9},
    )

    tube_energy = model.estimate_kwh(
        category="lighting",
        hours_per_day=8,
        specs={"wattage": 20},
    )

    assert bulb_energy == pytest.approx(0.072)
    assert tube_energy == pytest.approx(0.16)
    assert bulb_energy != tube_energy


def test_lighting_rejects_invalid_wattage(tmp_path):
    model = ApplianceModel(model_dir=tmp_path)

    with pytest.raises(ValueError):
        model.estimate_kwh(
            category="lighting",
            hours_per_day=5,
            specs={"wattage": 0},
        )
