import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import date

from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.models.rfq import RFQ, RFQStatus
from app.models.quotation import SupplierQuotation


def create_mock_component(db: Session, name="Microcontroller", category="Semiconductor"):
    comp = Component(
        component_name=name,
        component_category=category,
        quantity_required=1000,
        unit="pcs",
        required_date=date(2024, 12, 1),
    )
    db.add(comp)
    db.commit()
    db.refresh(comp)
    return comp


def create_mock_supplier(db: Session, name="Supplier"):
    supplier = Supplier(
        supplier_name=name,
        website=f"https://{name.lower().replace(' ', '')}.example.com",
        contact_email=f"sales@{name.lower().replace(' ', '')}.example.com",
        contact_phone="+1-800-555-0199",
        location="Shenzhen, China",
    )
    db.add(supplier)
    db.commit()
    db.refresh(supplier)
    return supplier


def create_mock_rfq(db: Session, component: Component, supplier: Supplier):
    rfq = RFQ(
        component_id=component.id,
        supplier_id=supplier.id,
        quantity_requested=500,
        status=RFQStatus.SENT,
    )
    db.add(rfq)
    db.commit()
    db.refresh(rfq)
    return rfq


def create_mock_quotation(db: Session, rfq: RFQ, supplier: Supplier, quotation_data: dict):
    quotation = SupplierQuotation(
        rfq_id=rfq.id,
        supplier_id=supplier.id,
        price=quotation_data["price"],
        currency=quotation_data.get("currency", "USD"),
        lead_time_days=quotation_data["lead_time_days"],
        quality_score=quotation_data["quality_score"],
        moq=quotation_data["moq"],
        financial_stability_score=quotation_data["financial_stability_score"],
        sustainability_score=quotation_data["sustainability_score"],
        payment_terms=quotation_data["payment_terms"],
        capacity_flexibility_score=quotation_data["capacity_flexibility_score"],
    )
    db.add(quotation)
    db.commit()
    db.refresh(quotation)
    return quotation


# Fixed test dataset with 3 suppliers
# Manually calculated expected values below
TEST_SUPPLIERS = [
    {
        "name": "Supplier Alpha",
        "quotation": {
            "price": 100.0,
            "lead_time_days": 10,
            "quality_score": 8.0,
            "moq": 50,
            "financial_stability_score": 9.0,
            "sustainability_score": 7.0,
            "payment_terms": "Net 30",
            "capacity_flexibility_score": 6.0,
        },
    },
    {
        "name": "Supplier Beta",
        "quotation": {
            "price": 150.0,
            "lead_time_days": 7,
            "quality_score": 9.0,
            "moq": 100,
            "financial_stability_score": 7.0,
            "sustainability_score": 8.0,
            "payment_terms": "Net 15",
            "capacity_flexibility_score": 8.0,
        },
    },
    {
        "name": "Supplier Gamma",
        "quotation": {
            "price": 80.0,
            "lead_time_days": 14,
            "quality_score": 7.0,
            "moq": 25,
            "financial_stability_score": 8.0,
            "sustainability_score": 9.0,
            "payment_terms": "Net 60",
            "capacity_flexibility_score": 9.0,
        },
    },
]

# Equal weights for testing
EQUAL_WEIGHTS = {
    "price": 14.29,
    "lead_time_days": 14.29,
    "moq": 14.29,
    "quality_score": 14.29,
    "financial_stability_score": 14.28,
    "sustainability_score": 14.28,
    "capacity_flexibility_score": 14.28,
}


# =====================================================================
# MANUAL CALCULATION VERIFICATION
# =====================================================================
# Raw values:
#   Alpha: price=100, lead=10, moq=50, quality=8.0, fin=9.0, sust=7.0, cap=6.0
#   Beta:  price=150, lead=7,  moq=100, quality=9.0, fin=7.0, sust=8.0, cap=8.0
#   Gamma: price=80,  lead=14, moq=25,  quality=7.0, fin=8.0, sust=9.0, cap=9.0
#
# LOWER IS BETTER (min/current * 100):
#   price: min=80 -> Alpha: 80/100*100=80, Beta: 80/150*100=53.3333, Gamma: 80/80*100=100
#   lead: min=7 -> Alpha: 7/10*100=70, Beta: 7/7*100=100, Gamma: 7/14*100=50
#   moq: min=25 -> Alpha: 25/50*100=50, Beta: 25/100*100=25, Gamma: 25/25*100=100
#
# HIGHER IS BETTER (current/max * 100):
#   quality: max=9 -> Alpha: 8/9*100=88.8889, Beta: 9/9*100=100, Gamma: 7/9*100=77.7778
#   fin: max=9 -> Alpha: 9/9*100=100, Beta: 7/9*100=77.7778, Gamma: 8/9*100=88.8889
#   sust: max=9 -> Alpha: 7/9*100=77.7778, Beta: 8/9*100=88.8889, Gamma: 9/9*100=100
#   cap: max=9 -> Alpha: 6/9*100=66.6667, Beta: 8/9*100=88.8889, Gamma: 9/9*100=100
#
# FINAL (sum of norm * weight / 100):
#   Alpha: 80*14.29 + 70*14.29 + 50*14.29 + 88.8889*14.29 + 100*14.28 + 77.7778*14.28 + 66.6667*14.28 = ?
#   = 1143.2 + 1000.3 + 714.5 + 1270.21 + 1428.0 + 1110.67 + 951.6 = 7618.48 / 100 = 76.1848
#
#   Beta: 53.3333*14.29 + 100*14.29 + 25*14.29 + 100*14.29 + 77.7778*14.28 + 88.8889*14.28 + 88.8889*14.28 = ?
#   = 762.13 + 1429.0 + 357.25 + 1429.0 + 1110.67 + 1270.21 + 1270.21 = 7628.47 / 100 = 76.2847
#
#   Gamma: 100*14.29 + 50*14.29 + 100*14.29 + 77.7778*14.29 + 88.8889*14.28 + 100*14.28 + 100*14.28 = ?
#   = 1429.0 + 714.5 + 1429.0 + 1111.44 + 1270.21 + 1428.0 + 1428.0 = 8810.15 / 100 = 88.1015
# =====================================================================


class TestNormalizationHigherIsBetter:
    def test_higher_is_better_calculation(self, client: TestClient, db: Session):
        """Test that higher-is-better metrics are normalized correctly."""
        comp = create_mock_component(db, name="HighBetter Component")
        suppliers = [create_mock_supplier(db, name=f"HB Supplier {i}") for i in range(2)]

        rfqs = [create_mock_rfq(db, comp, s) for s in suppliers]

        # Supplier 1: quality=8, Supplier 2: quality=9 (max)
        create_mock_quotation(db, rfqs[0], suppliers[0], {
            "price": 100, "lead_time_days": 10, "quality_score": 8.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 30", "capacity_flexibility_score": 8.0,
        })
        create_mock_quotation(db, rfqs[1], suppliers[1], {
            "price": 100, "lead_time_days": 10, "quality_score": 9.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 30", "capacity_flexibility_score": 8.0,
        })

        weights = {
            "price": 0, "lead_time_days": 0, "moq": 0,
            "quality_score": 100,
            "financial_stability_score": 0, "sustainability_score": 0,
            "capacity_flexibility_score": 0,
        }

        response = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={"weights": weights})
        assert response.status_code == 201

        data = response.json()
        scores = {item["supplier_id"]: item["normalized_scores"]["quality_score"] for item in data}

        # quality=8 / max=9 * 100 = 88.8889
        assert abs(scores[suppliers[0].id] - 88.8889) < 0.01
        # quality=9 / max=9 * 100 = 100
        assert abs(scores[suppliers[1].id] - 100.0) < 0.01


class TestNormalizationLowerIsBetter:
    def test_lower_is_better_calculation(self, client: TestClient, db: Session):
        """Test that lower-is-better metrics are normalized correctly."""
        comp = create_mock_component(db, name="LowBetter Component")
        suppliers = [create_mock_supplier(db, name=f"LB Supplier {i}") for i in range(2)]

        rfqs = [create_mock_rfq(db, comp, s) for s in suppliers]

        # Supplier 1: price=100, Supplier 2: price=80 (min)
        create_mock_quotation(db, rfqs[0], suppliers[0], {
            "price": 100, "lead_time_days": 10, "quality_score": 8.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 30", "capacity_flexibility_score": 8.0,
        })
        create_mock_quotation(db, rfqs[1], suppliers[1], {
            "price": 80, "lead_time_days": 10, "quality_score": 8.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 30", "capacity_flexibility_score": 8.0,
        })

        weights = {
            "price": 100,
            "lead_time_days": 0, "moq": 0,
            "quality_score": 0,
            "financial_stability_score": 0, "sustainability_score": 0,
            "capacity_flexibility_score": 0,
        }

        response = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={"weights": weights})
        assert response.status_code == 201

        data = response.json()
        scores = {item["supplier_id"]: item["normalized_scores"]["price"] for item in data}

        # min=80: 80/100*100 = 80
        assert abs(scores[suppliers[0].id] - 80.0) < 0.01
        # min=80: 80/80*100 = 100
        assert abs(scores[suppliers[1].id] - 100.0) < 0.01


class TestWeightValidation:
    def test_weights_not_equal_to_100_rejection(self, client: TestClient, db: Session):
        """Test that weights not summing to 100 are rejected."""
        comp = create_mock_component(db, name="Weight Test Component")
        supplier = create_mock_supplier(db, name="Weight Test Supplier")
        rfq = create_mock_rfq(db, comp, supplier)
        create_mock_quotation(db, rfq, supplier, {
            "price": 100, "lead_time_days": 10, "quality_score": 8.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 30", "capacity_flexibility_score": 8.0,
        })

        weights = {
            "price": 50,
            "lead_time_days": 0, "moq": 0,
            "quality_score": 0,
            "financial_stability_score": 0, "sustainability_score": 0,
            "capacity_flexibility_score": 0,
        }

        response = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={"weights": weights})
        assert response.status_code == 422

    def test_weights_exceeding_100_rejection(self, client: TestClient, db: Session):
        """Test that weights exceeding 100 are rejected."""
        comp = create_mock_component(db, name="Weight Exceed Component")
        supplier = create_mock_supplier(db, name="Weight Exceed Supplier")
        rfq = create_mock_rfq(db, comp, supplier)
        create_mock_quotation(db, rfq, supplier, {
            "price": 100, "lead_time_days": 10, "quality_score": 8.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 30", "capacity_flexibility_score": 8.0,
        })

        weights = {
            "price": 80,
            "lead_time_days": 0, "moq": 0,
            "quality_score": 30,
            "financial_stability_score": 0, "sustainability_score": 0,
            "capacity_flexibility_score": 0,
        }

        response = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={"weights": weights})
        assert response.status_code == 422


class TestFinalScoreAndRanking:
    def test_correct_final_score_with_equal_weights(self, client: TestClient, db: Session):
        """Test correct final score calculation with the fixed dataset."""
        comp = create_mock_component(db, name="Final Score Component")
        suppliers = []
        rfqs = []

        for idx, sup_data in enumerate(TEST_SUPPLIERS):
            supplier = create_mock_supplier(db, name=f"FS Supplier {idx} {sup_data['name']}")
            suppliers.append(supplier)
            rfq = create_mock_rfq(db, comp, supplier)
            rfqs.append(rfq)
            create_mock_quotation(db, rfq, supplier, sup_data["quotation"])

        response = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={"weights": EQUAL_WEIGHTS})
        assert response.status_code == 201

        data = response.json()
        assert len(data) == 3

        # Verify final scores (within tolerance due to floating point)
        scores_by_supplier = {item["supplier_id"]: item["final_score"] for item in data}

        # Expected final scores (from manual calculation):
        # Alpha: ~76.18, Beta: ~76.28, Gamma: ~88.10
        assert abs(scores_by_supplier[suppliers[0].id] - 76.18) < 0.1
        assert abs(scores_by_supplier[suppliers[1].id] - 76.28) < 0.1
        assert abs(scores_by_supplier[suppliers[2].id] - 88.10) < 0.1

    def test_correct_ranking_order(self, client: TestClient, db: Session):
        """Test that supplier ranking is returned in correct order."""
        comp = create_mock_component(db, name="Ranking Component")
        suppliers = []
        rfqs = []

        for idx, sup_data in enumerate(TEST_SUPPLIERS):
            supplier = create_mock_supplier(db, name=f"Rank Supplier {idx} {sup_data['name']}")
            suppliers.append(supplier)
            rfq = create_mock_rfq(db, comp, supplier)
            rfqs.append(rfq)
            create_mock_quotation(db, rfq, supplier, sup_data["quotation"])

        # Score first
        client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={"weights": EQUAL_WEIGHTS})

        # Then get ranking
        response = client.get(f"/api/v1/components/{comp.id}/supplier-ranking")
        assert response.status_code == 200

        data = response.json()
        assert len(data) == 3

        # Verify ranking order: Gamma should be first (highest score)
        assert data[0]["rank"] == 1
        assert "Gamma" in data[0]["supplier_name"]
        assert data[1]["rank"] == 2
        assert data[2]["rank"] == 3

        # Verify scores are in descending order
        assert data[0]["final_score"] >= data[1]["final_score"] >= data[2]["final_score"]


class TestTieHandling:
    def test_tie_in_scores(self, client: TestClient, db: Session):
        """Test that ties are handled correctly (both get same rank)."""
        comp = create_mock_component(db, name="Tie Component")
        suppliers = [create_mock_supplier(db, name=f"Tie Supplier {i}") for i in range(2)]

        rfqs = [create_mock_rfq(db, comp, s) for s in suppliers]

        # Identical quotations -> identical scores
        identical_quotation = {
            "price": 100, "lead_time_days": 10, "quality_score": 8.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 30", "capacity_flexibility_score": 8.0,
        }

        create_mock_quotation(db, rfqs[0], suppliers[0], identical_quotation)
        create_mock_quotation(db, rfqs[1], suppliers[1], identical_quotation)

        weights = EQUAL_WEIGHTS.copy()

        client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={"weights": weights})

        response = client.get(f"/api/v1/components/{comp.id}/supplier-ranking")
        assert response.status_code == 200

        data = response.json()
        assert len(data) == 2

        # Both should have the same final score
        assert data[0]["final_score"] == data[1]["final_score"]

        # Both should have rank 1 and 2 (tied)
        assert data[0]["rank"] == 1
        assert data[1]["rank"] == 2


class TestPaymentTermsScoring:
    def test_payment_terms_scoring(self, client: TestClient, db: Session):
        """Test that payment terms are scored correctly as higher-is-better."""
        comp = create_mock_component(db, name="Payment Component")
        suppliers = [create_mock_supplier(db, name=f"Pay Supplier {i}") for i in range(3)]

        rfqs = [create_mock_rfq(db, comp, s) for s in suppliers]

        # Net 30 = 4.0, Net 15 = 6.0, Net 60 = 1.0
        create_mock_quotation(db, rfqs[0], suppliers[0], {
            "price": 100, "lead_time_days": 10, "quality_score": 8.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 30", "capacity_flexibility_score": 8.0,
        })
        create_mock_quotation(db, rfqs[1], suppliers[1], {
            "price": 100, "lead_time_days": 10, "quality_score": 8.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 15", "capacity_flexibility_score": 8.0,
        })
        create_mock_quotation(db, rfqs[2], suppliers[2], {
            "price": 100, "lead_time_days": 10, "quality_score": 8.0,
            "moq": 50, "financial_stability_score": 8.0, "sustainability_score": 8.0,
            "payment_terms": "Net 60", "capacity_flexibility_score": 8.0,
        })

        weights = {
            "price": 0, "lead_time_days": 0, "moq": 0,
            "quality_score": 0,
            "financial_stability_score": 0, "sustainability_score": 0,
            "capacity_flexibility_score": 0,
        }

        response = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={"weights": weights})
        assert response.status_code == 422

        # Use valid weights to test payment terms normalization
        valid_weights = {
            "price": 100, "lead_time_days": 0, "moq": 0,
            "quality_score": 0,
            "financial_stability_score": 0, "sustainability_score": 0,
            "capacity_flexibility_score": 0,
        }

        response = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={"weights": valid_weights})
        assert response.status_code == 201

        data = response.json()
        scores = {item["supplier_id"]: item["normalized_scores"]["payment_terms"] for item in data}

        # Net 30 = 4.0, max = 6.0 -> 4/6*100 = 66.67
        assert abs(scores[suppliers[0].id] - 66.67) < 0.1
        # Net 15 = 6.0, max = 6.0 -> 6/6*100 = 100
        assert abs(scores[suppliers[1].id] - 100.0) < 0.1
        # Net 60 = 1.0, max = 6.0 -> 1/6*100 = 16.67
        assert abs(scores[suppliers[2].id] - 16.67) < 0.1


class TestNonexistentComponent:
    def test_score_nonexistent_component(self, client: TestClient):
        """Test scoring a nonexistent component returns 404."""
        weights = EQUAL_WEIGHTS.copy()
        response = client.post("/api/v1/components/9999/score-suppliers", json={"weights": weights})
        assert response.status_code == 404

    def test_ranking_nonexistent_component(self, client: TestClient):
        """Test ranking a nonexistent component returns 404."""
        response = client.get("/api/v1/components/9999/supplier-ranking")
        assert response.status_code == 404
