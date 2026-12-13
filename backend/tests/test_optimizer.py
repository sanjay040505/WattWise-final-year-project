from app.ml.models.appliance_model import ApplianceModel
from app.optimization.optimizer import ApplianceUsage, optimize


def test_no_reduction_needed_when_within_budget():
    model = ApplianceModel()
    usages = [ApplianceUsage("lighting", 4)]
    result = optimize(usages, duration_days=30,
                      budget=1_000_000, appliance_model=model)
    assert result.budget_met
    assert result.appliances[0].recommended_hours == 4


def test_reduces_flexible_appliance_before_essential():
    model = ApplianceModel()
    usages = [
        ApplianceUsage("air_conditioner", 8),
        ApplianceUsage("refrigerator", 24),
    ]
    # A tight budget forces reduction; AC (high flexibility) should be cut
    # before refrigerator (flexibility 'none', min_hours 24).
    result = optimize(usages, duration_days=30,
                      budget=500, appliance_model=model)

    ac_result = next(
        a for a in result.appliances if a.category == "air_conditioner")
    fridge_result = next(
        a for a in result.appliances if a.category == "refrigerator")

    assert ac_result.recommended_hours < 8
    assert fridge_result.recommended_hours == 24  # essential load untouched


def test_respects_minimum_hours_even_if_budget_unmet():
    model = ApplianceModel()
    usages = [ApplianceUsage("refrigerator", 24)]
    result = optimize(usages, duration_days=30,
                      budget=1, appliance_model=model)
    # Refrigerator has flexibility 'none' / min_hours 24 -> cannot be reduced
    assert result.appliances[0].recommended_hours == 24
    assert not result.budget_met


def test_tod_shift_opportunity_flagged_for_shiftable_appliance():
    model = ApplianceModel()
    # Usage high enough to land in a paid TNEB slab (not the 0-100 free tier)
    # so shifting actually has a non-zero rate to save against.
    usages = [ApplianceUsage("washing_machine", 1),
              ApplianceUsage("air_conditioner", 6)]
    result = optimize(usages, duration_days=30,
                      budget=1_000_000, appliance_model=model)

    # washing_machine is marked shiftable in the catalog -> should surface a
    # ToD shift opportunity; air_conditioner is not shiftable (thermal
    # comfort load) -> should not, even though it's the larger consumer.
    shifted_categories = {o.category for o in result.tod_shift_opportunities}
    assert "washing_machine" in shifted_categories
    assert "air_conditioner" not in shifted_categories
    assert result.tod_total_saving > 0

    # Regression guard: a per-appliance DAILY saving can never legitimately
    # exceed that appliance's own DAILY energy cost share of the total bill
    # (a unit-scale bug here previously mixed period cost with daily kWh,
    # producing a >10x-inflated "average rate" and absurd savings figures).
    washing_machine_kwh = next(
        o.daily_kwh for o in result.tod_shift_opportunities if o.category == "washing_machine"
    )
    naive_daily_rate_ceiling = result.original_cost / \
        result.duration_days / result.projected_daily_kwh
    saving_per_kwh = next(
        o.estimated_saving for o in result.tod_shift_opportunities if o.category == "washing_machine"
    ) / washing_machine_kwh
    assert saving_per_kwh < naive_daily_rate_ceiling


def test_non_shiftable_essential_appliance_has_no_tod_opportunity():
    model = ApplianceModel()
    usages = [ApplianceUsage("refrigerator", 24)]
    result = optimize(usages, duration_days=30,
                      budget=1_000_000, appliance_model=model)
    assert result.tod_shift_opportunities == []
    assert result.tod_total_saving == 0


def test_multiple_configurations_of_same_category_are_preserved():
    model = ApplianceModel()

    usages = [
        ApplianceUsage(
            category="lighting",
            hours_per_day=4,
            configuration_id="lights-room-1",
        ),
        ApplianceUsage(
            category="lighting",
            hours_per_day=6,
            configuration_id="lights-room-2",
        ),
    ]

    result = optimize(
        usages,
        duration_days=30,
        budget=1_000_000,
        appliance_model=model,
    )

    assert len(result.appliances) == 2

    ids = {a.configuration_id for a in result.appliances}

    assert ids == {"lights-room-1", "lights-room-2"}

    first = next(
        a for a in result.appliances
        if a.configuration_id == "lights-room-1"
    )
    second = next(
        a for a in result.appliances
        if a.configuration_id == "lights-room-2"
    )

    assert first.original_hours == 4
    assert second.original_hours == 6


def test_custom_appliance_consumption_includes_quantity():
    model = ApplianceModel()

    usages = [
        ApplianceUsage(
            category="other",
            hours_per_day=2,
            configuration_id="iron-box-1",
            quantity=2,
            custom_name="Iron Box",
            custom_watts=1000,
        )
    ]

    result = optimize(
        usages,
        duration_days=30,
        budget=1_000_000,
        appliance_model=model,
    )

    # 1000 W × 2 hours × 2 units / 1000 = 4 kWh/day
    assert result.projected_daily_kwh == 4.0
    assert result.projected_total_kwh == 120.0

    appliance = result.appliances[0]

    assert appliance.label == "Iron Box"
    assert appliance.quantity == 2
    assert appliance.daily_kwh == 4.0


def test_custom_appliances_with_same_category_remain_independent():
    model = ApplianceModel()

    usages = [
        ApplianceUsage(
            category="other",
            hours_per_day=2,
            configuration_id="iron-1",
            custom_name="Iron Box",
            custom_watts=1000,
        ),
        ApplianceUsage(
            category="other",
            hours_per_day=3,
            configuration_id="cooler-1",
            custom_name="Air Cooler",
            custom_watts=200,
        ),
    ]

    result = optimize(
        usages,
        duration_days=30,
        budget=1_000_000,
        appliance_model=model,
    )

    assert len(result.appliances) == 2

    assert result.projected_daily_kwh == 2.6

    labels = {a.label for a in result.appliances}

    assert labels == {"Iron Box", "Air Cooler"}


def test_quantity_scales_catalog_appliance_consumption():
    model = ApplianceModel()

    single = optimize(
        [
            ApplianceUsage(
                category="lighting",
                hours_per_day=4,
                configuration_id="single",
                quantity=1,
            )
        ],
        duration_days=30,
        budget=1_000_000,
        appliance_model=model,
    )

    multiple = optimize(
        [
            ApplianceUsage(
                category="lighting",
                hours_per_day=4,
                configuration_id="multiple",
                quantity=3,
            )
        ],
        duration_days=30,
        budget=1_000_000,
        appliance_model=model,
    )

    assert abs(
        multiple.projected_daily_kwh
        - single.projected_daily_kwh * 3
    ) < 0.001


def test_duplicate_configuration_ids_are_rejected():
    model = ApplianceModel()

    usages = [
        ApplianceUsage(
            category="lighting",
            hours_per_day=4,
            configuration_id="duplicate",
        ),
        ApplianceUsage(
            category="fan",
            hours_per_day=5,
            configuration_id="duplicate",
        ),
    ]

    import pytest

    with pytest.raises(ValueError, match="unique ID"):
        optimize(
            usages,
            duration_days=30,
            budget=1_000_000,
            appliance_model=model,
        )
