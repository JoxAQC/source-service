from logic import calculate_inventory_metrics
from models import Parameters, SKUInput, ABCXYZConfig, Thresholds
import json

skus = [
    SKUInput(
        sku_id="SKU01",
        description="Test 1",
        stock=100,
        unit_cost=10,
        lead_time=30,
        history=[10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10]
    )
]

params = Parameters(
    service_level=95.0,
    abc_xyz_matrix={"C_Z": ABCXYZConfig(ss=1.0, rop=2.0, max_lot=6.0)},
    thresholds=Thresholds()
)

res = calculate_inventory_metrics(skus, params)
print("LOT:", [r.metrics.lot_calculated for r in res])
print("MAX:", [r.metrics.max_calculated for r in res])
