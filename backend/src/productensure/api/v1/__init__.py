"""API v1 router aggregating auth, tenant, onboarding, and admin routes."""

from fastapi import APIRouter

from productensure.api.v1.admin import router as admin_router
from productensure.api.v1.alerts import router as alerts_router
from productensure.api.v1.auth import root_auth_router
from productensure.api.v1.auth import router as auth_router
from productensure.api.v1.batches import router as batches_router
from productensure.api.v1.cdp_verify import router as cdp_verify_router
from productensure.api.v1.company_settings import router as company_settings_router
from productensure.api.v1.inventory import router as inventory_router
from productensure.api.v1.members import router as members_router
from productensure.api.v1.onboarding import router as onboarding_router
from productensure.api.v1.packages import router as packages_router
from productensure.api.v1.partners import router as partners_router
from productensure.api.v1.products import router as products_router
from productensure.api.v1.public_verify import router as public_verify_router
from productensure.api.v1.qr_jobs import router as qr_jobs_router
from productensure.api.v1.sales import router as sales_router
from productensure.api.v1.shipments import router as shipments_router
from productensure.api.v1.stock360 import router as stock360_router
from productensure.api.v1.units import router as units_router

v1_router = APIRouter(prefix="/api/v1")
v1_router.include_router(auth_router)
v1_router.include_router(root_auth_router)
v1_router.include_router(members_router)
v1_router.include_router(company_settings_router)
v1_router.include_router(partners_router)
v1_router.include_router(onboarding_router)
v1_router.include_router(products_router)
v1_router.include_router(batches_router)
v1_router.include_router(qr_jobs_router)
v1_router.include_router(packages_router)
v1_router.include_router(stock360_router)
v1_router.include_router(units_router)
v1_router.include_router(shipments_router)
v1_router.include_router(inventory_router)
v1_router.include_router(sales_router)
v1_router.include_router(alerts_router)
v1_router.include_router(public_verify_router)
v1_router.include_router(cdp_verify_router)
v1_router.include_router(admin_router)
