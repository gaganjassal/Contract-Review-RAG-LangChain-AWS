"""/documents - ingest, list, inspect and delete contracts (versioned CRUD)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel

from app.api.deps import Services, get_services
from app.services.ingestion import AmendmentError
from app.services.loaders import UnsupportedDocument
from app.services.store import ContractNotFound

router = APIRouter(prefix="/documents", tags=["documents"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class IngestResponse(BaseModel):
    contract_id: str
    version: int
    kind: str
    chunks_added: int
    chunks_superseded: int
    changed_clauses: list[str]


@router.post("", response_model=IngestResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: Annotated[UploadFile, File(description="Contract or amendment: .md, .pdf or .docx")],
    contract_id: Annotated[str | None, Form()] = None,
    vendor: Annotated[str | None, Form()] = None,
    doc_type: Annotated[str | None, Form()] = None,
    svc: Services = Depends(get_services),
) -> IngestResponse:
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File larger than 10 MB")
    overrides = {"contract_id": contract_id, "vendor": vendor, "doc_type": doc_type}
    try:
        result = svc.ingestion.ingest_file(file.filename or "upload.md", data, overrides)
    except UnsupportedDocument as e:
        raise HTTPException(415, str(e)) from e
    except ContractNotFound as e:
        raise HTTPException(404, f"Amendment targets unknown contract {e}") from e
    except AmendmentError as e:
        raise HTTPException(422, str(e)) from e
    return IngestResponse(**result.__dict__)


@router.get("")
def list_documents(svc: Services = Depends(get_services)) -> list[dict]:
    return svc.store.list_contracts()


@router.get("/{contract_id}")
def get_document(contract_id: str, svc: Services = Depends(get_services)) -> dict:
    contract = svc.store.get_contract(contract_id)
    if contract is None:
        raise HTTPException(404, f"Unknown contract {contract_id}")
    return {
        **contract,
        "versions": svc.store.list_versions(contract_id),
        "chunks": svc.store.all_chunks(contract_id),
    }


@router.delete("/{contract_id}")
def delete_document(contract_id: str, svc: Services = Depends(get_services)) -> dict:
    try:
        n = svc.store.delete_contract(contract_id)
    except ContractNotFound as e:
        raise HTTPException(404, f"Unknown contract {contract_id}") from e
    return {"contract_id": contract_id, "chunks_deleted": n}
