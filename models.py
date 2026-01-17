from typing import List, Dict, Optional
from pydantic import BaseModel, Field

class ABCXYZConfig(BaseModel):
    ss: float
    rop: float
    max_lot: float

class ThresholdsCV(BaseModel):
    low: float = 0.4
    high: float = 0.7

class ThresholdsCost(BaseModel):
    low: float = 0.8
    high: float = 0.95

class Thresholds(BaseModel):
    cv: ThresholdsCV = Field(default_factory=ThresholdsCV)
    cost: ThresholdsCost = Field(default_factory=ThresholdsCost)

class Parameters(BaseModel):
    service_level: float = 95.0
    inventory_days: int = 30
    avg_lt_months: float = 0.6
    std_lt_months: float = 1.2
    abc_xyz_matrix: Dict[str, ABCXYZConfig]
    thresholds: Thresholds = Field(default_factory=Thresholds)

class SKUInput(BaseModel):
    sku_id: str
    description: str
    stock: float
    unit_cost: float
    lead_time: int
    history: List[float]

class OptimizationRequest(BaseModel):
    parameters: Parameters
    skus: List[SKUInput]

class SKUMetrics(BaseModel):
    average: float
    cv: float
    stability: str
    abc: str
    xyz: str
    ss_calculated: float
    rop_calculated: float
    lot_calculated: float
    accumulated_cost_percent: float
    annual_cost: float
    cost_percent: float
    abc_desc: str
    service_level: float

class SKUOutput(BaseModel):
    sku_id: str
    metrics: SKUMetrics

class OptimizationResponse(BaseModel):
    status: str
    data: List[SKUOutput]
