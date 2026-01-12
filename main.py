from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from models import OptimizationRequest, OptimizationResponse, SKUOutput
from logic import calculate_inventory_metrics
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Inventory Optimizer Service", version="1.0.0")

# CORS Configuration
origins = [
    "http://localhost:8080",
    "http://localhost:5173",
    "*" # Allow all for development ease
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.post("/optimize", response_model=OptimizationResponse)
async def optimize_inventory(request: OptimizationRequest):
    logger.info(f"Received optimization request for {len(request.skus)} SKUs")
    
    try:
        results = calculate_inventory_metrics(request.skus, request.parameters)
        return OptimizationResponse(status="success", data=results)
    except Exception as e:
        logger.error(f"Error processing optimization request: {str(e)}")
        # In a real scenario we might return a 500 or 400 depending on the error
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/health")
def health_check():
    return {"status": "ok"}
