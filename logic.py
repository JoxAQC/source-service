import pandas as pd
import numpy as np
from typing import List, Dict
from models import SKUInput, Parameters, SKUOutput, SKUMetrics

def calculate_inventory_metrics(skus: List[SKUInput], params: Parameters) -> List[SKUOutput]:
    if not skus:
        return []

    # 1. Prepare data
    data = []
    for sku in skus:
        data.append({
            "sku_id": sku.sku_id,
            "description": sku.description,
            "stock": sku.stock,
            "unit_cost": sku.unit_cost,
            "lead_time": sku.lead_time,
            "history": sku.history
        })
    
    df = pd.DataFrame(data)

    # 2. Vectorized Calculations
    
    # Average Monthly Demand
    # Assuming history is a list of numbers. We take the mean.
    df['average'] = df['history'].apply(lambda x: np.mean(x) if x else 0)
    
    # Standard Deviation
    df['std_dev'] = df['history'].apply(lambda x: np.std(x, ddof=1) if len(x) > 1 else 0)
    
    # Coefficient of Variation (CV)
    # Handle division by zero: if average is 0, CV is 0 (or technically undefined, but we treat as 0 for "Sin consumo" logic later if needed, or just 0)
    df['cv'] = df.apply(lambda row: row['std_dev'] / row['average'] if row['average'] > 0 else 0, axis=1)

    # Stability (XYZ)
    # thresholds.cv.low / high
    cv_low = params.thresholds.cv.low
    cv_high = params.thresholds.cv.high

    def get_xyz(row):
        if row['average'] == 0:
            return "Sin consumo" # Or Z? User said "Si Promedio == 0 -> "Sin consumo""
        if row['cv'] < cv_low:
            return "X"
        elif row['cv'] < cv_high:
            return "Y"
        else:
            return "Z"

    df['xyz'] = df.apply(get_xyz, axis=1)
    
    # Calculate textual stability for output
    def get_stability(xyz):
        if xyz == "X": return "Estable"
        if xyz == "Y": return "Regular"
        if xyz == "Z": return "No estable"
        return "Sin consumo"
    
    df['stability'] = df['xyz'].apply(get_stability)

    # Cost Last 12 Months
    # Sum of last 12 values of history * unit_cost
    def calculate_annual_cost(row):
        hist = row['history']
        # Take last 12 max
        last_12 = hist[-12:] if len(hist) > 0 else [0]
        return sum(last_12) * row['unit_cost']

    df['annual_cost'] = df.apply(calculate_annual_cost, axis=1)

    # % Cost
    total_cost = df['annual_cost'].sum()
    if total_cost > 0:
        df['cost_percent'] = df['annual_cost'] / total_cost
    else:
        df['cost_percent'] = 0

    # Pareto Cumulative
    df = df.sort_values(by='cost_percent', ascending=False)
    df['accumulated_cost_percent'] = df['cost_percent'].cumsum()

    # Classification ABC
    cost_low = params.thresholds.cost.low
    cost_high = params.thresholds.cost.high

    def get_abc(accumulated):
        if accumulated <= cost_low:
            return "A"
        elif accumulated <= cost_high:
            return "B"
        else:
            return "C"
    
    # Adjust for ABC logic: strictly speaking, the first item that crosses the threshold might be the start of the next class,
    # or the end of the previous. Standard Pareto includes the item that makes it cross usually in the higher class until cut off.
    # Simple logic: <= 0.8 is A. If it jumps from 0.79 to 0.81, 0.81 is B? Or A? 
    # Usually, if it's close to 0.8, it's A. Let's stick to the condition provided: <= low -> A.
    
    df['abc'] = df['accumulated_cost_percent'].apply(get_abc)

    # Add description for ABC (Alto/Medio/Bajo)
    def get_abc_desc(abc):
        if abc == "A": return "Alto"
        if abc == "B": return "Medio"
        return "Bajo"
    
    df['abc_desc'] = df['abc'].apply(get_abc_desc)

    # 9. Parameter Assignment
    # Segment = ABC + "_" + XYZ (e.g. "A_X")
    # Only valid if XYZ is X, Y, Z. If "Sin consumo", we might need a default or treat as Z?
    # Let's assume params.abc_xyz_matrix has keys like "A_X", "A_Y", "A_Z", etc.
    # If "Sin consumo", we'll default to C_Z settings or similar safe default? 
    # User didn't specify "Sin consumo" config. Let's Map "Sin consumo" to "C_Z" for safety or handle gracefully.
    
    def get_segment_params(row):
        abc = row['abc']
        xyz = row['xyz']
        
        # Fallback for "Sin consumo" -> treat as Z for parameter lookup if needed, 
        # but calculations will result in 0 anyway since average is 0.
        lookup_xyz = xyz if xyz in ["X", "Y", "Z"] else "Z"
        
        segment = f"{abc}_{lookup_xyz}"
        
        config = params.abc_xyz_matrix.get(segment)
        if not config:
            # Fallback if key missing, use C_Z or Z generic
            # Try finding a default
            config = params.abc_xyz_matrix.get("C_Z") 
        
        return config

    # Apply configuration
    df['config_ss'] = df.apply(lambda r: get_segment_params(r).ss if get_segment_params(r) else 0, axis=1)
    df['config_rop'] = df.apply(lambda r: get_segment_params(r).rop if get_segment_params(r) else 0, axis=1)
    df['config_max_lot'] = df.apply(lambda r: get_segment_params(r).max_lot if get_segment_params(r) else 0, axis=1)

    # 10. Suggested Calculations
    # SS = Average * Factor_SS (Months)
    df['ss_calculated'] = df['average'] * df['config_ss']
    
    # ROP = (Average * Lead Time Months) + SS
    # Lead time is in days. Convert to months: lead_time / 30
    df['rop_calculated'] = (df['average'] * (df['config_rop'])) + df['ss_calculated']
    
    # Lot = Average * Factor_Lot (Months)
    df['lot_calculated'] = df['average'] * df['config_max_lot'] + df['rop_calculated']

    # Service Level Calculation
    # Variables hardcoded as requested
    AVG_LT_MONTHS = 0.6
    STD_LT_MONTHS = 1.2
    
    from statistics import NormalDist
    
    def calculate_service_level(row):
        # BH6 = AVG_LT_MONTHS (5)
        # BE6 = std_dev
        # BF6 = average
        # BG6 = STD_LT_MONTHS (3)
        # Combined Error = SQRT((BH6 * BE6^2) + (BF6^2) * BG6^2)
        
        avg = row['average']
        std = row['std_dev']
        
        term1 = AVG_LT_MONTHS * (std ** 2)
        term2 = (avg ** 2) * (STD_LT_MONTHS ** 2)
        
        combined_error = np.sqrt(term1 + term2)
        
        # Service Level = SI.ERROR(DISTR.NORM.ESTAND.N(AV6/BI6;VERDADERO);0)
        # AV6 = ss_calculated
        # BI6 = combined_error
        
        if combined_error == 0:
            return 0.0
            
        z_score = row['ss_calculated'] / combined_error
        
        # CDF of standard normal distribution
        try:
            return NormalDist().cdf(z_score)
        except:
            return 0.0

    df['service_level'] = df.apply(calculate_service_level, axis=1)

    # Debug Printing
    print("\nDEBUG: Classification & Metrics (Short Summary)")
    # Select key columns for readability
    debug_cols = [
        'sku_id', 'average', 'cv', 'stability', 
        'annual_cost', 'cost_percent', 'accumulated_cost_percent',
        'abc_desc', 'abc', 'xyz', 'ss_calculated', 'rop_calculated', 'lot_calculated', 'service_level'
    ]
    # Check if cols exist (paranoid check, though valid per logic)
    print(df[debug_cols].to_markdown(index=False, floatfmt=".2f"))

    print("\nDEBUG: Full Data (Columns)")
    print(df.columns.tolist())

    # Format Output
    results = []
    # Sort back to original order or keep sorted by Pareto? 
    # Usually preserving input order is nice, but Pareto sort is also useful. 
    # Let's sort by sku_id or keep Pareto. User didn't specify. Pareto order is usually expected in result list for ABC analysis.
    
    for _, row in df.iterrows():
        metrics = SKUMetrics(
            average=float(row['average']),
            cv=float(row['cv']),
            stability=row['stability'],
            abc=row['abc'],
            xyz=str(row['xyz']),
            ss_calculated=float(row['ss_calculated']),
            rop_calculated=float(row['rop_calculated']),
            lot_calculated=float(row['lot_calculated']),
            accumulated_cost_percent=float(row['accumulated_cost_percent']),
            annual_cost=float(row['annual_cost']),
            cost_percent=float(row['cost_percent']),
            abc_desc=row['abc_desc'],
            service_level=float(row['service_level'])
        )
        results.append(SKUOutput(sku_id=row['sku_id'], metrics=metrics))
        
    return results
