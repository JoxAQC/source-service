import requests
import json

url = "http://localhost:8081/optimize"

payload = {
  "parameters": {
    "service_level": 95,
    "inventory_days": 30,
    "abc_xyz_matrix": {
      "A_X": { "ss": 0.5, "rop": 0.5, "max_lot": 1 },
      "B_X": { "ss": 0.5, "rop": 0.5, "max_lot": 1 },
      "C_Z": { "ss": 1, "rop": 1, "max_lot": 1 },
      "A_Y": { "ss": 0.5, "rop": 0.5, "max_lot": 1 },
      "B_Y": { "ss": 0.5, "rop": 0.5, "max_lot": 1 },
      "C_Y": { "ss": 1, "rop": 1, "max_lot": 1 },
      "A_Z": { "ss": 1, "rop": 1, "max_lot": 1 },
      "B_Z": { "ss": 1, "rop": 1, "max_lot": 1 },
      "C_X": { "ss": 1, "rop": 1, "max_lot": 1 }
    },
    "thresholds": {
      "cv": { "low": 0.4, "high": 0.7 },
      "cost": { "low": 0.8, "high": 0.95 }
    }
  },
  "skus": [
    {
      "sku_id": "SKU-001",
      "description": "Product 1 (High Value, Stable)",
      "stock": 100,
      "unit_cost": 100.0,
      "lead_time": 30,
      "history": [100, 102, 98, 101, 99, 100, 100, 100, 100, 100, 100, 100] 
      # Avg 100, Low Var -> A_X maybe?
    },
    {
      "sku_id": "SKU-002",
      "description": "Product 2 (Low Value, Erratic)",
      "stock": 50,
      "unit_cost": 10.0,
      "lead_time": 15,
      "history": [10, 0, 5, 20, 0, 0, 15, 5, 0, 10, 5, 0]
      # Avg ~5.8, High Var -> C_Z?
    }
  ]
}

try:
    print("Sending request...")
    response = requests.post(url, json=payload)
    print(f"Status Code: {response.status_code}")
    if response.status_code == 200:
        print("Response JSON:")
        print(json.dumps(response.json(), indent=2))
    else:
        print("Error:", response.text)
except Exception as e:
    print(f"Request failed: {e}")
