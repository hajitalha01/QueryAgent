from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SchemaColumnResponse(BaseModel):
    name: str
    data_type: str
    nullable: bool
    default: str | None = None
    primary_key: bool
    ordinal_position: int


class SchemaPrimaryKeyResponse(BaseModel):
    name: str | None = None
    columns: list[str] = Field(default_factory=list)


class SchemaForeignKeyResponse(BaseModel):
    name: str | None = None
    constrained_columns: list[str] = Field(default_factory=list)
    referred_schema: str | None = None
    referred_table: str | None = None
    referred_columns: list[str] = Field(default_factory=list)


class SchemaIndexResponse(BaseModel):
    name: str | None = None
    columns: list[str] = Field(default_factory=list)
    unique: bool = False
    primary: bool = False


class SchemaTableResponse(BaseModel):
    schema_name: str = Field(alias="schema")
    name: str
    type: str
    columns: list[SchemaColumnResponse] = Field(default_factory=list)
    primary_key: SchemaPrimaryKeyResponse = Field(
        default_factory=SchemaPrimaryKeyResponse
    )
    foreign_keys: list[SchemaForeignKeyResponse] = Field(default_factory=list)
    indexes: list[SchemaIndexResponse] = Field(default_factory=list)

    model_config = ConfigDict(populate_by_name=True)


class SchemaDefinitionResponse(BaseModel):
    name: str
    tables: list[SchemaTableResponse] = Field(default_factory=list)


class SchemaRelationshipResponse(BaseModel):
    name: str | None = None
    source_schema: str
    source_table: str
    source_columns: list[str] = Field(default_factory=list)
    target_schema: str
    target_table: str | None = None
    target_columns: list[str] = Field(default_factory=list)


class SchemaSummaryResponse(BaseModel):
    schema_names: list[str] = Field(default_factory=list)
    table_count: int = 0
    view_count: int = 0
    column_count: int = 0
    relationship_count: int = 0
    index_count: int = 0


class SchemaDocumentResponse(BaseModel):
    format_version: int = 1
    schemas: list[SchemaDefinitionResponse] = Field(default_factory=list)
    relationships: list[SchemaRelationshipResponse] = Field(
        default_factory=list
    )


class SchemaIntrospectionResponse(SchemaDocumentResponse):
    connection_id: str
    company_id: str
    fingerprint: str
    summary: SchemaSummaryResponse


class SchemaMetadataResponse(SchemaDocumentResponse):
    connection_id: str
    company_id: str
    fingerprint: str
    schema_version: int
    last_introspected_at: datetime
    summary: SchemaSummaryResponse


class SchemaStoredSummaryResponse(BaseModel):
    connection_id: str
    company_id: str
    fingerprint: str
    schema_version: int
    last_introspected_at: datetime
    summary: SchemaSummaryResponse


class SchemaRefreshChangesResponse(BaseModel):
    tables_added: int = 0
    tables_removed: int = 0
    tables_changed: int = 0
    columns_added: int = 0
    columns_removed: int = 0
    relationships_added: int = 0
    relationships_removed: int = 0
    indexes_added: int = 0
    indexes_removed: int = 0


class SchemaRefreshResponse(BaseModel):
    connection_id: str
    company_id: str
    status: Literal["created", "updated", "unchanged"]
    fingerprint: str
    previous_fingerprint: str | None = None
    schema_version: int
    last_introspected_at: datetime
    summary: SchemaSummaryResponse
    changes: SchemaRefreshChangesResponse


def schema_document(metadata: dict[str, Any]) -> dict[str, Any]:
    return {
        "format_version": metadata.get("format_version", 1),
        "schemas": metadata.get("schemas") or [],
        "relationships": metadata.get("relationships") or []
    }
