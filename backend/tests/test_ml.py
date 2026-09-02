import pytest
import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import date, datetime, timezone, timedelta

from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.models.rfq import RFQ, RFQStatus
from app.models.quotation import SupplierQuotation
from app.models.purchase_order import PurchaseOrder, POStatus

from app.ml.synthetic_data import generate_synthetic_historical_data, SYNTHETIC_DATA_DISCLAIMER
from app.ml.feature_engineering import prepare_training_data, CATEGORY_ENCODING
from app.ml.model_training import ModelTrainer
from app.ml.prediction import predict_from_features, determine_risk_level


def create_mock_component(db: Session, name="ML Component", category="Semiconductor"):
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


def create_mock_supplier(db: Session, name="ML Supplier"):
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


def create_mock_supplier_component(db: Session, component: Component, supplier: Supplier):
    link = SupplierComponent(
        supplier_id=supplier.id,
        component_id=component.id,
        confidence_score=0.85,
        discovery_source="mock_provider",
        verification_status="verified",
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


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


def create_mock_quotation(db: Session, rfq: RFQ, supplier: Supplier):
    quotation = SupplierQuotation(
        rfq_id=rfq.id,
        supplier_id=supplier.id,
        price=12.50,
        currency="USD",
        lead_time_days=14,
        quality_score=8.5,
        moq=100,
        financial_stability_score=9.0,
        sustainability_score=7.5,
        payment_terms="Net 30",
        capacity_flexibility_score=8.0,
    )
    db.add(quotation)
    db.commit()
    db.refresh(quotation)
    return quotation


def create_mock_po(db: Session, component: Component, supplier: Supplier, quotation: SupplierQuotation):
    po = PurchaseOrder(
        po_number="PO-TEST01",
        component_id=component.id,
        supplier_id=supplier.id,
        quotation_id=quotation.id,
        quantity=500,
        unit_price=12.50,
        total_value=6250.00,
        required_inventory_date=datetime.now(timezone.utc) + timedelta(days=30),
        promised_delivery_date=datetime.now(timezone.utc) + timedelta(days=20),
        status=POStatus.PLACED,
    )
    db.add(po)
    db.commit()
    db.refresh(po)
    return po


class TestSyntheticDataGeneration:
    def test_generate_synthetic_data(self):
        """Test that synthetic data is generated correctly."""
        df = generate_synthetic_historical_data(n_samples=100, random_seed=42)

        assert len(df) == 100
        assert "supplier_reliability" in df.columns
        assert "historical_on_time_rate" in df.columns
        assert "days_until_availability" in df.columns
        assert "missed_required_date" in df.columns
        assert "data_label" in df.columns

    def test_synthetic_data_labeled(self):
        """Test that synthetic data is clearly labeled."""
        df = generate_synthetic_historical_data(n_samples=10)
        assert all(df["data_label"] == SYNTHETIC_DATA_DISCLAIMER)

    def test_synthetic_data_reproducible(self):
        """Test that synthetic data is reproducible with same seed."""
        df1 = generate_synthetic_historical_data(n_samples=50, random_seed=42)
        df2 = generate_synthetic_historical_data(n_samples=50, random_seed=42)
        assert df1.equals(df2)

    def test_synthetic_data_ranges(self):
        """Test that synthetic data values are in expected ranges."""
        df = generate_synthetic_historical_data(n_samples=100)

        assert df["supplier_reliability"].between(0, 1).all()
        assert df["quality_score"].between(0, 10).all()
        assert df["financial_stability"].between(0, 10).all()
        assert df["missed_required_date"].isin([0, 1]).all()


class TestFeatureEngineering:
    def test_prepare_training_data(self):
        """Test feature preparation for training."""
        df = generate_synthetic_historical_data(n_samples=50)
        X, y_reg, y_clf = prepare_training_data(df)

        assert len(X) == 50
        assert len(y_reg) == 50
        assert len(y_clf) == 50
        assert "component_category_encoded" in X.columns

    def test_category_encoding(self):
        """Test that component categories are encoded correctly."""
        assert CATEGORY_ENCODING["Semiconductor"] == 0
        assert CATEGORY_ENCODING["Passive"] == 1
        assert CATEGORY_ENCODING["Active"] == 2


class TestModelTraining:
    def test_train_regression_models(self):
        """Test that regression models are trained correctly."""
        trainer = ModelTrainer(random_seed=42)
        metrics = trainer.train(n_samples=200)

        assert "regression_metrics" in metrics
        assert "HistGradientBoosting" in metrics["regression_metrics"]
        assert "RandomForest" in metrics["regression_metrics"]
        assert "MAE" in metrics["regression_metrics"]["HistGradientBoosting"]
        assert "RMSE" in metrics["regression_metrics"]["HistGradientBoosting"]

    def test_train_classification_models(self):
        """Test that classification models are trained correctly."""
        trainer = ModelTrainer(random_seed=42)
        metrics = trainer.train(n_samples=200)

        assert "classification_metrics" in metrics
        assert "Precision" in metrics["classification_metrics"]["HistGradientBoosting"]
        assert "Recall" in metrics["classification_metrics"]["HistGradientBoosting"]
        assert "ROC-AUC" in metrics["classification_metrics"]["HistGradientBoosting"]

    def test_model_reproducibility(self):
        """Test that model training is reproducible."""
        trainer1 = ModelTrainer(random_seed=42)
        metrics1 = trainer1.train(n_samples=100)

        trainer2 = ModelTrainer(random_seed=42)
        metrics2 = trainer2.train(n_samples=100)

        assert metrics1["regression_metrics"] == metrics2["regression_metrics"]
        assert metrics1["classification_metrics"] == metrics2["classification_metrics"]

    def test_model_save_load(self, tmp_path):
        """Test that models can be saved and loaded."""
        import app.ml.model_training as mt
        original_dir = mt.MODEL_DIR
        mt.MODEL_DIR = str(tmp_path)

        try:
            trainer = ModelTrainer(random_seed=42)
            trainer.train(n_samples=100)
            paths = trainer.save_models()

            assert "regression_path" in paths
            assert "classification_path" in paths

            # Load and verify
            new_trainer = ModelTrainer(random_seed=42)
            new_trainer.load_models()

            assert new_trainer.best_regression_model is not None
            assert new_trainer.best_classification_model is not None
        finally:
            mt.MODEL_DIR = original_dir


class TestPrediction:
    def test_predict_from_features(self):
        """Test prediction directly from features."""
        trainer = ModelTrainer(random_seed=42)
        trainer.train(n_samples=200)

        features = {
            "supplier_reliability": 0.85,
            "historical_on_time_rate": 0.85,
            "historical_delay_rate": 0.15,
            "quality_score": 8.5,
            "financial_stability": 9.0,
            "capacity_flexibility": 8.0,
            "quoted_lead_time": 14,
            "order_quantity": 500,
            "moq_ratio": 5.0,
            "component_category_encoded": 0,
        }

        result = predict_from_features(features)

        assert "predicted_days" in result
        assert "delay_probability" in result
        assert "risk_level" in result
        assert result["predicted_days"] > 0
        assert 0 <= result["delay_probability"] <= 1
        assert result["risk_level"] in ["low", "medium", "high"]

    def test_risk_level_determination(self):
        """Test risk level determination."""
        assert determine_risk_level(0.2) == "low"
        assert determine_risk_level(0.5) == "medium"
        assert determine_risk_level(0.8) == "high"

    def test_prediction_output_ranges(self):
        """Test that prediction outputs are in valid ranges."""
        trainer = ModelTrainer(random_seed=42)
        trainer.train(n_samples=200)

        features = {
            "supplier_reliability": 0.9,
            "historical_on_time_rate": 0.9,
            "historical_delay_rate": 0.1,
            "quality_score": 9.0,
            "financial_stability": 9.0,
            "capacity_flexibility": 9.0,
            "quoted_lead_time": 10,
            "order_quantity": 100,
            "moq_ratio": 1.0,
            "component_category_encoded": 0,
        }

        result = predict_from_features(features)

        assert result["predicted_days"] >= 0
        assert 0 <= result["delay_probability"] <= 1


class TestPredictionAPI:
    def test_train_endpoint(self, client: TestClient):
        """Test the training endpoint."""
        response = client.post("/api/v1/ml/train?n_samples=200")
        assert response.status_code == 200

        data = response.json()
        assert "regression_metrics" in data
        assert "classification_metrics" in data
        assert data["data_label"] == "SYNTHETIC DATA"

    def test_prediction_endpoint(self, client: TestClient, db: Session):
        """Test the prediction endpoint."""
        # Train models first
        client.post("/api/v1/ml/train?n_samples=200")

        # Create test data
        comp = create_mock_component(db, name="Pred Component")
        supplier = create_mock_supplier(db, name="Pred Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)
        po = create_mock_po(db, comp, supplier, quotation)

        # Get prediction
        response = client.get(f"/api/v1/ml/purchase-orders/{po.id}/prediction")
        assert response.status_code == 200

        data = response.json()
        assert "predicted_arrival_date" in data
        assert "delay_probability" in data
        assert "risk_level" in data
        assert data["risk_level"] in ["low", "medium", "high"]

    def test_prediction_nonexistent_po(self, client: TestClient):
        """Test prediction for nonexistent purchase order."""
        client.post("/api/v1/ml/train?n_samples=100")
        response = client.get("/api/v1/ml/purchase-orders/9999/prediction")
        assert response.status_code == 404

    def test_prediction_delivered_po(self, client: TestClient, db: Session):
        """Test prediction for delivered purchase order."""
        client.post("/api/v1/ml/train?n_samples=100")

        comp = create_mock_component(db, name="Delivered Component")
        supplier = create_mock_supplier(db, name="Delivered Supplier")
        create_mock_supplier_component(db, comp, supplier)
        rfq = create_mock_rfq(db, comp, supplier)
        quotation = create_mock_quotation(db, rfq, supplier)

        po = PurchaseOrder(
            po_number="PO-DEL01",
            component_id=comp.id,
            supplier_id=supplier.id,
            quotation_id=quotation.id,
            quantity=100,
            unit_price=10.00,
            total_value=1000.00,
            required_inventory_date=datetime.now(timezone.utc) + timedelta(days=30),
            status=POStatus.DELIVERED,
        )
        db.add(po)
        db.commit()
        db.refresh(po)

        response = client.get(f"/api/v1/ml/purchase-orders/{po.id}/prediction")
        assert response.status_code == 400
