"""Versioned references only, never a calibrated model or actual kit identification."""
from .thuy_phuoc import reference

NO2_PHOTO_SHA256 = "6a7c777c8f0ee9f0167f0952d36737a31c5a1e82a7188d5898bc3cc09f3708bc"
NO3_PHOTO_SHA256 = "12bc22adba96282c690c8204ee1ed92d878cee82297019fbd2f48f4dce1eeb90"


def catalog():
    nh4_card = reference()
    return [
        {
            "analyte": "NO2", "kit": "Sera", "revision": "04410-2015-06",
            "sample_ml": 5, "reaction_seconds": 300,
            "chart_levels": [0, .5, 1, 2, 5], "unit": "mg/L NO2",
            "source": "https://www.sera.de/fileadmin/user_upload/manuals/sourcefiles/04410_sera_Nitrit-Test_2015-06_INT.pdf",
            "directions_reference": {
                "revision": "owner-sera-no2-directions-photo-20261207-v1", "kit_label": "Sera 04410",
                "source": "User-supplied INDOBIO instructions graphic, 2026-12-07",
                "source_sha256": "7604f1a4547ed6ca94040d9164bbc145fcf3afe2de0495ab16e90ab4676e17ed",
                "sample_ml": 5, "reagent_drops": [5, 5], "reaction_seconds": 300,
                "identifies_separate_photo_card": False,
            },
            "other_chart": {
                "revision": "new-comparator", "levels": ["≤0.01", "0.2", "0.5", "0.8", "1", "1.5", "2", "5"],
                "source": "https://www.sera.de/fileadmin/user_upload/manuals/sourcefiles/4001942044103-4001942560412-4001942560719-04410-GBI_Nitrite_Test_Farbkarte_INT.pdf",
            },
            "photo_references": [{
                "revision": "owner-no2-photo-20261207-v1", "kit": None,
                "kit_identity_verified": False, "source": "User-supplied NO2 card photograph, 2026-12-07",
                "source_sha256": NO2_PHOTO_SHA256,
                "chart_levels": [0, .25, .5, 1, 2, 5], "printed_unit": "mg/L",
                "water_matrix_labels": ["Freshwater", "Saltwater"],
                "status": "photo_reference_only; does not identify the card as Sera or authorize a Sera calibration",
            }],
        },
        {
            "analyte": "NO3", "kit": "VASTOCEAN", "revision": "unverified",
            "sample_ml": 5, "reaction_seconds": 120, "chart_levels": [], "unit": "mg/L NO3",
            "status": "retailer directions; verify actual kit instructions and powder dosing",
            "directions_source": "https://seasunaquarium.com/shop/images/stories/product_link/vastocean%20no3%20test%2001.jpg",
            "directions_photo_sha256": "0fc0ca5b54f75aa423708f1103e9f8787b4652844729d3fb67a1cc854913453a",
            "photo_reference": {
                "revision": "owner-vastocean-no3-photo-20261207-v1",
                "source": "User-supplied VASTOCEAN NO3 product/card photograph, 2026-12-07",
                "source_sha256": NO3_PHOTO_SHA256, "printed_unit": "mg NO3-/L",
                "actual_kit_revision_verified": False, "automatic_matrix_conversion": False,
                "chart_scales": [
                    {"water_matrix": "seawater", "chart_levels": [0, 6, 12.5, 25, 50]},
                    {"water_matrix": "freshwater", "chart_levels": [0, 12.5, 25, 50, 100]},
                ],
                "status": "photo_reference_only; select the printed water matrix; no blanket multiplier",
            },
        },
        {
            "analyte": "NH3", "kit": "Thủy Phước", "revision": "unverified",
            "sample_ml": 5, "reaction_seconds": 600,
            "chart_levels": nh4_card["chart_levels"], "unit": None, "printed_unit": "mg/L",
            "reference": nh4_card,
            "directions_reference": {
                "revision": "owner-ammonia-directions-photo-20261207-v1",
                "source": "User-supplied ammonia kit box directions photograph, 2026-12-07",
                "source_sha256": "1a8dafd7ee7db9b3de376f433c00c86718b323ecad708fe42bb0c3619f7d947e",
                "sample_ml": 5, "reagent_drops": [5, 5], "reaction_seconds": 600, "view": "side",
                "kit_identity_verified": False,
            },
            "status": "supplied box directions corroborate 5 mL, 5+5 drops, approximately 10 minutes and side view; photo card brand and chemical accuracy remain unverified",
        },
    ]
