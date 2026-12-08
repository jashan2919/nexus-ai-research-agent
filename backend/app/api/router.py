from fastapi import APIRouter

from app.api.routes import (
    auth,
    collections,
    conversations,
    dashboard,
    documents,
    health,
    reports,
    research,
    search,
    settings,
)

api_router = APIRouter()
for module in (health, auth, collections, documents, search, research, conversations, reports, settings, dashboard):
    api_router.include_router(module.router)
