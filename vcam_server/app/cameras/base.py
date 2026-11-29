"""Shared Pydantic base for the camera document (kept separate to avoid import cycles)."""
from pydantic import BaseModel as _PydanticModel
from pydantic import ConfigDict


class BaseModel(_PydanticModel):
    # Fields with defaults are always present in responses: say so in the OpenAPI schema, so the
    # generated TypeScript types (vcam_client) do not mark them optional.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
