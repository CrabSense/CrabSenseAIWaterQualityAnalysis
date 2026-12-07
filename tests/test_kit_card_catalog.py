"""Photo references must not silently identify a kit or transform measured values."""
from water_ai.catalog import catalog
from water_ai.calibration import KITS


def test_no2_unknown_photo_is_separate_from_supported_sera_recipe():
    no2 = next(item for item in catalog() if item["analyte"] == "NO2")
    card = no2["photo_references"][0]
    assert no2["kit"] == KITS["NO2"] == "Sera"
    assert no2["chart_levels"] == [0, .5, 1, 2, 5]
    assert card["chart_levels"] == [0, .25, .5, 1, 2, 5]
    assert card["kit"] is None and card["kit_identity_verified"] is False


def test_no3_preserves_both_printed_scales_without_multiplication():
    no3 = next(item for item in catalog() if item["analyte"] == "NO3")
    card = no3["photo_reference"]
    scales = {item["water_matrix"]: item["chart_levels"] for item in card["chart_scales"]}
    assert scales == {"seawater": [0, 6, 12.5, 25, 50], "freshwater": [0, 12.5, 25, 50, 100]}
    assert scales["freshwater"][1] != 2 * scales["seawater"][1]
    assert card["automatic_matrix_conversion"] is False
    assert no3["chart_levels"] == []  # No implicit choice of water matrix.
    assert no3["reaction_seconds"] == 120


def test_nh4_catalog_uses_current_card_without_validating_recipe_or_brand():
    nh3 = next(item for item in catalog() if item["analyte"] == "NH3")
    assert nh3["chart_levels"] == [0, .5, 1, 3, 5]
    assert nh3["reference"]["revision"] == "owner-nh4-photo-20261207-v2"
    assert nh3["reference"]["kit_identity_verified"] is False
    assert nh3["reference"]["chemical_accuracy_validated"] is False
    assert nh3["unit"] is None
    assert nh3["reaction_seconds"] == nh3["directions_reference"]["reaction_seconds"] == 600
    assert nh3["directions_reference"]["view"] == "side"
