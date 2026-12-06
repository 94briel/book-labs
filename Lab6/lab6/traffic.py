# traffic.py
"""Steady background customers, so Prometheus always has something to measure."""
import os
import random
import time

import httpx

ORDERS_URL = os.environ.get("ORDERS_URL", "http://orders:8000")
PAYMENTS_URL = os.environ.get("PAYMENTS_URL", "http://payments:8000")

with httpx.Client(timeout=3) as client:
    while True:
        payment = {"order_id": random.randint(1001, 1999), "amount": round(random.uniform(5, 300), 2)}
        for method, url, body in (
            ("GET", f"{ORDERS_URL}/orders", None),
            ("POST", f"{PAYMENTS_URL}/payments", payment),
        ):
            try:
                client.request(method, url, json=body)
            except httpx.HTTPError:
                pass  # a refused connection is just a customer who gave up
        time.sleep(1)
