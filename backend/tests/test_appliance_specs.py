
import pytest

from app.core.appliance_specs import compute_effective_watts


def test_higher_star_rating_reduces_ac_wattage():
    watts_3star = compute_effective_watts(
        "air_conditioner",
        1500,
        {"capacity_ton": 1.5, "star_rating": 3, "inverter": False},
    )

    watts_5star = compute_effective_watts(
        "air_conditioner",
        1500,
        {"capacity_ton": 1.5, "star_rating": 5, "inverter": False},
    )

    assert watts_5star < watts_3star


def test_inverter_ac_uses_less_power_than_non_inverter():
    non_inverter = compute_effective_watts(
        "air_conditioner",
        1500,
        {"capacity_ton": 1.5, "star_rating": 3, "inverter": False},
    )

    inverter = compute_effective_watts(
        "air_conditioner",
        1500,
        {"capacity_ton": 1.5, "star_rating": 3, "inverter": True},
    )

    assert inverter < non_inverter


def test_larger_ac_tonnage_uses_more_power():
    small = compute_effective_watts(
        "air_conditioner",
        1500,
        {"capacity_ton": 1.0, "star_rating": 3, "inverter": False},
    )

    large = compute_effective_watts(
        "air_conditioner",
        1500,
        {"capacity_ton": 2.0, "star_rating": 3, "inverter": False},
    )

    assert large > small


def test_empty_specs_falls_back_to_base_watts():
    watts = compute_effective_watts("air_conditioner", 1500, {})

    assert watts == 1500


def test_bldc_fan_uses_far_less_power_than_standard():
    standard = compute_effective_watts(
        "fan", 75, {"motor_type": "standard"}
    )

    bldc = compute_effective_watts(
        "fan", 75, {"motor_type": "bldc_5star"}
    )

    assert bldc < standard / 2


def test_unknown_category_returns_base_watts_unchanged():
    watts = compute_effective_watts(
        "unknown_appliance", 60, {"anything": 1}
    )

    assert watts == 60


# Lighting wattage tests


def test_lighting_uses_manually_entered_wattage():
    watts = compute_effective_watts(
        "lighting", 60, {"wattage": 12}
    )

    assert watts == 12


def test_lighting_uses_default_wattage_when_not_provided():
    watts = compute_effective_watts(
        "lighting", 60, {}
    )

    assert watts == 9


def test_different_lighting_configurations_have_independent_wattages():
    led_bulb = compute_effective_watts(
        "lighting", 60, {"wattage": 9}
    )

    led_tube = compute_effective_watts(
        "lighting", 60, {"wattage": 20}
    )

    assert led_bulb == 9
    assert led_tube == 20
    assert led_bulb != led_tube


@pytest.mark.parametrize("invalid_wattage", [0, -1])
def test_lighting_rejects_non_positive_wattage(invalid_wattage):
    with pytest.raises(ValueError):
        compute_effective_watts(
            "lighting", 60, {"wattage": invalid_wattage}
        )
