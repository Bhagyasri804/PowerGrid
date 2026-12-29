"""Tests for meter reading validation, slab billing calculation, and duplicate bill prevention."""

import json
import unittest
from datetime import date, timedelta

from database import execute_db, query_one
from services.billing_service import (
    BillingError,
    calculate_bill_breakdown,
    compute_late_fee_for_bill,
    generate_bill_from_reading,
    validate_meter_reading,
)
from tests.test_base import PowerGridTestCase


class TestBillingAndReadings(PowerGridTestCase):
    def test_meter_reading_validation_rejects_negative_and_decrease(self):
        with self.assertRaises(BillingError):
            validate_meter_reading(500, 450)
        with self.assertRaises(BillingError):
            validate_meter_reading(-10, 100)
        self.assertEqual(validate_meter_reading(1200, 1450), 250.0)

    def test_slab_based_billing_calculation_accuracy(self):
        tariff = {
            "id": 1,
            "name": "Test Residential",
            "connection_type": "residential",
            "slabs_json": json.dumps([
                {"min_units": 0, "max_units": 100, "rate": 3.5},
                {"min_units": 101, "max_units": 300, "rate": 5.5},
                {"min_units": 301, "max_units": None, "rate": 8.0},
            ]),
            "fixed_charge": 100.0,
            "additional_charge_label": "Fuel Adj.",
            "additional_charge_amount": 50.0,
            "tax_percent": 10.0,
            "late_fee_percent": 2.0,
            "late_fee_fixed": 25.0,
            "grace_days": 5,
        }
        # 350 kWh: 100*3.5=350 + 200*5.5=1100 + 50*8.0=400 => energy 1850
        # subtotal = 1850 + 100 + 50 = 2000; tax 10% = 200; total = 2200
        bd = calculate_bill_breakdown(1000, 1350, tariff)
        self.assertEqual(bd["units_consumed"], 350.0)
        self.assertEqual(bd["energy_charge"], 1850.0)
        self.assertEqual(bd["subtotal"], 2000.0)
        self.assertEqual(bd["tax_amount"], 200.0)
        self.assertEqual(bd["total_amount"], 2200.0)
        self.assertEqual(len(bd["slabs"]), 3)

    def test_pending_reading_cannot_generate_bill_and_duplicate_prevented(self):
        with self.app.app_context():
            pending = query_one("SELECT id FROM meter_readings WHERE status = 'pending' LIMIT 1")
            officer = query_one("SELECT id FROM users WHERE username = 'billing1'")
            self.assertIsNotNone(pending)
            with self.assertRaises(BillingError):
                generate_bill_from_reading(pending["id"], officer["id"])

            # Find a verified reading without a bill
            ready = query_one(
                """
                SELECT mr.id FROM meter_readings mr
                LEFT JOIN bills b ON b.connection_id = mr.connection_id AND b.billing_period = mr.billing_period
                WHERE mr.status = 'verified' AND b.id IS NULL LIMIT 1
                """
            )
            self.assertIsNotNone(ready)
            res = generate_bill_from_reading(ready["id"], officer["id"])
            self.assertTrue(res["bill_number"].startswith("PG-BILL-"))

            # Duplicate attempt must fail
            with self.assertRaises(BillingError):
                generate_bill_from_reading(ready["id"], officer["id"])

    def test_late_fee_computation(self):
        with self.app.app_context():
            bill = query_one("SELECT * FROM bills WHERE status = 'pending' LIMIT 1")
            self.assertIsNotNone(bill)
            # Before due date -> 0 late fee
            due = date.fromisoformat(bill["due_date"])
            self.assertEqual(compute_late_fee_for_bill(bill, as_of_date=due), 0.0)
            # Well after grace period -> positive late fee
            fee = compute_late_fee_for_bill(bill, as_of_date=due + timedelta(days=30))
            self.assertGreater(fee, 0.0)

    def test_technician_reading_form_rejects_lower_reading(self):
        self.login("tech1", "Tech@123")
        with self.app.app_context():
            conn = query_one(
                """
                SELECT c.id, m.current_reading
                FROM connections c JOIN meters m ON m.connection_id = c.id
                WHERE c.service_area = 'North Zone' LIMIT 1
                """
            )
        token = self.get_csrf("/technician/readings/new")
        resp = self.client.post(
            "/technician/readings/new",
            data={
                "csrf_token": token,
                "connection_id": conn["id"],
                "billing_period": "2029-05",
                "reading_date": "2029-05-20",
                "current_reading": max(0, conn["current_reading"] - 50),
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"cannot be lower than previous reading", resp.data)


if __name__ == "__main__":
    unittest.main()
