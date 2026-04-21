import pandas as pd
import numpy as np
from typing import List, Dict
from models import SKUInput, Parameters, SKUOutput, SKUMetrics

def calculate_inventory_metrics(skus: List[SKUInput], params: Parameters) -> List[SKUOutput]:
    if not skus:
        return []

    # 1. Prepare data
    data = []
    suppliers_data = []
    for sku in skus:
        data.append({
            "sku_id": sku.sku_id,
            "description": sku.description,
            "stock": sku.stock,
            "unit_cost": sku.unit_cost,
            "lead_time": sku.lead_time,
            "history": sku.history,
            "sku_service_level": getattr(sku, 'service_level', None)
        })
        if getattr(sku, 'suppliers', None):
            for supp in sku.suppliers:
                suppliers_data.append({
                    "sku_id": sku.sku_id,
                    "supplier_name": supp.supplier_name,
                    "supplier_price": supp.supplier_price,
                    "lead_time_avg": supp.lead_time_dias,
                    "lead_time_std": supp.lead_time_std_dias
                })
    
    df = pd.DataFrame(data)
    if suppliers_data:
        df_suppliers = pd.DataFrame(suppliers_data)
    else:
        df_suppliers = pd.DataFrame(columns=["sku_id", "supplier_name", "supplier_price", "lead_time_avg", "lead_time_std"])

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
    df['prev_accumulated'] = df['accumulated_cost_percent'] - df['cost_percent']
    
    cost_low = params.thresholds.cost.low
    cost_high = params.thresholds.cost.high

    def get_abc(row):
        # Si el acumulado anterior era menor al threshold, este producto entra a la categoría
        if row['prev_accumulated'] < cost_low:
            return "A"
        elif row['prev_accumulated'] < cost_high:
            return "B"
        else:
            return "C"
            
    df['abc'] = df.apply(get_abc, axis=1)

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

    # Apply configuration for config_max_lot
    df['config_max_lot'] = df.apply(lambda r: get_segment_params(r).max_lot if get_segment_params(r) else 0, axis=1)

    # 10. Suggested Calculations with Probabilistic Approach & Supplier Optimization
    from statistics import NormalDist
    holding_rate = 0.20

    def optimize_inventory(row):
        sku_id = row['sku_id']
        sku_sl = row.get('sku_service_level')
        target_ns = sku_sl if pd.notnull(sku_sl) else getattr(params, 'service_level', 95.0)
        sl_val = target_ns if target_ns <= 1.0 else target_ns / 100.0
        
        try:
            sl_val = min(max(sl_val, 0.0001), 0.9999)
            z_score = NormalDist().inv_cdf(sl_val)
        except:
            z_score = 0.0
            
        avg_d = row['average']
        std_d = row['std_dev']
        current_unit_cost = row['unit_cost']
        current_lt_days = row['lead_time']
        
        best_supplier_name = None
        min_total_cost = float('inf')
        best_ss = 0
        best_rop = 0
        best_lt_days = current_lt_days
        supplier_count = 0
        
        if sku_id in df_suppliers['sku_id'].values:
            sku_suppliers = df_suppliers[df_suppliers['sku_id'] == sku_id]
            supplier_count = len(sku_suppliers)
            
            for _, supp in sku_suppliers.iterrows():
                lt_avg_months = supp['lead_time_avg'] / 30.0
                lt_std_months = supp['lead_time_std'] / 30.0
                price = supp['supplier_price']
                
                term_demand = lt_avg_months * (std_d ** 2)
                term_leadtime = (avg_d ** 2) * (lt_std_months ** 2)
                combined_error = np.sqrt(term_demand + term_leadtime)
                
                ss_calc = z_score * combined_error
                rop_calc = (avg_d * lt_avg_months) + ss_calc
                
                annual_demand = avg_d * 12
                purchase_cost = annual_demand * price
                holding_cost = ss_calc * price * holding_rate
                
                total_cost = purchase_cost + holding_cost
                
                if total_cost < min_total_cost:
                    min_total_cost = total_cost
                    best_supplier_name = supp['supplier_name']
                    best_ss = ss_calc
                    best_rop = rop_calc
                    best_lt_days = supp['lead_time_avg']
        else:
            lt_avg_months = current_lt_days / 30.0
            lt_std_months = getattr(params, 'std_lt_months', 0.0)
            
            term_demand = lt_avg_months * (std_d ** 2)
            term_leadtime = (avg_d ** 2) * (lt_std_months ** 2)
            combined_error = np.sqrt(term_demand + term_leadtime)
            
            best_ss = z_score * combined_error
            best_rop = (avg_d * lt_avg_months) + best_ss
            best_lt_days = current_lt_days
            supplier_count = 0
            
        return pd.Series({
            'z_score': z_score,
            'ss_calculated': np.ceil(best_ss) if best_ss > 0 else 0,
            'rop_calculated': np.ceil(best_rop) if best_rop > 0 else 0,
            'optimum_supplier_name': best_supplier_name,
            'lead_time_optimized': best_lt_days,
            'supplier_count': supplier_count,
            'service_level_target': sl_val
        })

    opt_results = df.apply(optimize_inventory, axis=1)
    df = pd.concat([df, opt_results], axis=1)
    
    # -------------------------------------------------------------------------
    # NUEVO CÁLCULO: Lote Económico (Q*) y Nivel Máximo (Max)
    # -------------------------------------------------------------------------
    # S = Costo administrativo de emitir una orden. Estimado inicial: $30
    ordering_cost = getattr(params, 'ordering_cost', 30.0) 
    # H = Costo de mantener inventario (asumimos 20% anual como estándar)
    holding_rate = getattr(params, 'holding_rate', 0.20)

    def calculate_q_star(row):
        annual_demand = row['average'] * 12
        # Utilizamos el costo unitario del SKU para calcular el costo de almacenamiento
        holding_cost = row['unit_cost'] * holding_rate
        
        # Fórmula Q* = Raíz( (2 * D * S) / H )
        if holding_cost > 0 and annual_demand > 0:
            q_star = np.sqrt((2 * annual_demand * ordering_cost) / holding_cost)
            return np.ceil(q_star)
        
        # Fallback a matriz antigua si el costo o la demanda son 0
        return np.ceil((row['average'] * row['config_max_lot']) + row['rop_calculated'])

    # 1. Calculamos el Lote a pedir (Q*)
    df['lot_calculated'] = df.apply(calculate_q_star, axis=1)
    
    # 2. Calculamos el Nivel Máximo del almacén (ROP + Lote)
    df['max_calculated'] = df['rop_calculated'] + df['lot_calculated']
    
    # 3. Asignamos el Service Level para el output
    df['service_level'] = df['service_level_target']
    
    # Kraljic segmentation
    max_lead_time = df['lead_time_optimized'].max()
    if pd.isna(max_lead_time) or max_lead_time == 0:
        max_lead_time = 30
        
    def get_kraljic(row):
        abc = row.get("abc", "C")
        lt = row['lead_time_optimized']
        sup_count = row['supplier_count']
        
        is_mono_proveedor = 1 if sup_count <= 1 else 0
        abc_score = 1.0 if abc == 'A' else (0.5 if abc == 'B' else 0.2)
        x_score = (is_mono_proveedor * 0.7) + ((lt / max_lead_time) * 0.3)
        
        if abc_score >= 0.7 and x_score >= 0.5: return "Estratégico"
        elif abc_score >= 0.7 and x_score < 0.5: return "Palanca"
        elif abc_score < 0.7 and x_score >= 0.5: return "Cuello de Botella"
        else: return "Rutinario/No Crítico"
        
    df['kraljic_category'] = df.apply(get_kraljic, axis=1)

    # Debug Printing
    print("\nDEBUG: Classification & Metrics (Short Summary)")
    # Select key columns for readability
    debug_cols = [
        'sku_id', 'average', 'cv', 'stability', 
        'annual_cost', 'cost_percent', 'accumulated_cost_percent',
        'abc_desc', 'abc', 'xyz', 'ss_calculated', 'rop_calculated', 'lot_calculated', 'max_calculated', 'service_level',
        'kraljic_category', 'optimum_supplier_name'
    ]
    # Check if cols exist (paranoid check, though valid per logic)
    print(df[debug_cols].to_markdown(index=False, floatfmt=".2f"))

    print("\nDEBUG: Full Data (Columns)")
    print(df.columns.tolist())

    # Format Output
    results = []
    
    for _, row in df.iterrows():
        metrics = SKUMetrics(
            average=float(row['average']),
            cv=float(row['cv']),
            stability=row['stability'],
            abc=row['abc'],
            xyz=str(row['xyz']),
            ss_calculated=int(row['ss_calculated']),
            rop_calculated=int(row['rop_calculated']),
            lot_calculated=int(row['lot_calculated']),
            max_calculated=int(row['max_calculated']),
            accumulated_cost_percent=float(row['accumulated_cost_percent']),
            annual_cost=float(row['annual_cost']),
            cost_percent=float(row['cost_percent']),
            abc_desc=row['abc_desc'],
            service_level=float(row['service_level']),
            z_score=float(row['z_score']),
            optimum_supplier_name=str(row['optimum_supplier_name']) if pd.notnull(row['optimum_supplier_name']) else None,
            supplier_count=int(row['supplier_count']),
            kraljic_category=str(row['kraljic_category'])
        )
        results.append(SKUOutput(sku_id=row['sku_id'], metrics=metrics))
        
    return results
