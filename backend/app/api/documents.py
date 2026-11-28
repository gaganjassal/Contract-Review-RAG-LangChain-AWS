"""/documents - ingest, list, inspect and delete contracts (versioned CRUD)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel

from app.api.deps import Services, get_services
from app.core.auth import Principal, current_user, require_editor
from app.services.ingestion import AmendmentError
from app.services.loaders import UnsupportedDocument
from app.services.store import ContractNotFound

# Reading needs a signed-in user; changing the library needs a contract editor (require_editor).
router = APIRouter(prefix="/documents", tags=["documents"], dependencies=[Depends(current_user)])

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
    _editor: Principal = Depends(require_editor),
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


@router.get("/{contract_id}/clauses")
def get_clauses(contract_id: str, svc: Services = Depends(get_services)) -> dict:
    """Clauses in document order: current text plus every earlier version (for the viewer)."""
    contract = svc.store.get_contract(contract_id)
    if contract is None:
        raise HTTPException(404, f"Unknown contract {contract_id}")
    return {"contract": contract, "clauses": svc.store.clause_history(contract_id)}


@router.get("/{contract_id}/file")
def get_file(contract_id: str, version: int = 1, svc: Services = Depends(get_services)) -> Response:
    """The original uploaded file of a version (v1 = the contract, v2+ = each amendment)."""
    f = svc.store.get_file(contract_id, version)
    if f is None:
        raise HTTPException(404, f"No stored file for {contract_id} v{version}")
    return Response(
        content=bytes(f["data"]),
        media_type=f["content_type"],
        headers={"Content-Disposition": f'inline; filename="{f["filename"]}"'},
    )


@router.delete("/{contract_id}")
def delete_document(
    contract_id: str,
    svc: Services = Depends(get_services),
    _editor: Principal = Depends(require_editor),
) -> dict:
    try:
        n = svc.store.delete_contract(contract_id)
    except ContractNotFound as e:
        raise HTTPException(404, f"Unknown contract {contract_id}") from e
    return {"contract_id": contract_id, "chunks_deleted": n}
