from app.services.nemotron_client import NemotronClient, NemotronConfig
from app.services.requirement_extraction_service import RequirementExtractionService, requirement_extraction_service
from app.services.deterministic_extraction import extract_from_text, new_requirement_object, extract_technical_criteria, compute_confidence
from app.services.saved_search_service import (
    create_saved_search,
    get_saved_search_for_user,
    list_saved_searches_for_user,
    delete_saved_search_for_user,
    DuplicateSavedSearchNameError,
    SavedSearchNotFoundError,
)

__all__ = [
    "NemotronClient",
    "NemotronConfig",
    "RequirementExtractionService",
    "requirement_extraction_service",
    "extract_from_text",
    "new_requirement_object",
    "extract_technical_criteria",
    "compute_confidence",
    "create_saved_search",
    "get_saved_search_for_user",
    "list_saved_searches_for_user",
    "delete_saved_search_for_user",
    "DuplicateSavedSearchNameError",
    "SavedSearchNotFoundError",
]