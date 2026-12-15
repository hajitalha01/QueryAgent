
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.company import Company
from app.models.database_connection import DatabaseConnection
from app.models.user import User
from app.services.schema_file_storage import delete_schema_file
from app.schemas.company import (
    CompanyCreate,
    CompanyUpdate,
    CompanyResponse,
)
from app.api.dependencies import get_current_user


router = APIRouter(prefix="/companies", tags=["Companies"])


@router.post(
    "/",
    response_model=CompanyResponse,
    status_code=status.HTTP_201_CREATED
)
def create_company(
    company_data: CompanyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    company = Company(
        name=company_data.name.strip(),
        owner_user_id=current_user.id
    )

    db.add(company)
    db.commit()
    db.refresh(company)

    return CompanyResponse(
        id=str(company.id),
        owner_user_id=str(company.owner_user_id),
        name=company.name,
        created_at=company.created_at,
        updated_at=company.updated_at
    )


@router.get("/", response_model=list[CompanyResponse])
def get_companies(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    companies = db.scalars(
        select(Company)
        .where(Company.owner_user_id == current_user.id)
        .order_by(Company.created_at.desc())
    ).all()

    return [
        CompanyResponse(
            id=str(company.id),
            owner_user_id=str(company.owner_user_id),
            name=company.name,
            created_at=company.created_at,
            updated_at=company.updated_at
        )
        for company in companies
    ]


@router.get("/{company_id}", response_model=CompanyResponse)
def get_company(
    company_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    company = db.scalar(
        select(Company).where(
            Company.id == company_id,
            Company.owner_user_id == current_user.id
        )
    )

    if not company:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found"
        )

    return CompanyResponse(
        id=str(company.id),
        owner_user_id=str(company.owner_user_id),
        name=company.name,
        created_at=company.created_at,
        updated_at=company.updated_at
    )


@router.put("/{company_id}", response_model=CompanyResponse)
def update_company(
    company_id: UUID,
    company_data: CompanyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    company = db.scalar(
        select(Company).where(
            Company.id == company_id,
            Company.owner_user_id == current_user.id
        )
    )

    if not company:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found"
        )

    company.name = company_data.name.strip()

    db.commit()
    db.refresh(company)

    return CompanyResponse(
        id=str(company.id),
        owner_user_id=str(company.owner_user_id),
        name=company.name,
        created_at=company.created_at,
        updated_at=company.updated_at
    )


@router.delete("/{company_id}")
def delete_company(
    company_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    company = db.scalar(
        select(Company).where(
            Company.id == company_id,
            Company.owner_user_id == current_user.id
        )
    )

    if not company:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found"
        )

    # Capture the company's connection ids before deletion: the database
    # cascades to their connections/snapshots, and the derived JSON files
    # must be removed afterwards using these ids.
    connection_ids = list(
        db.scalars(
            select(DatabaseConnection.id).where(
                DatabaseConnection.company_id == company.id
            )
        ).all()
    )

    db.delete(company)
    db.commit()

    # Deletion is committed; now remove each connection's JSON file.
    # File failures are logged by the storage service and never fail here.
    for connection_id in connection_ids:
        delete_schema_file(connection_id)

    return {"message": "Company deleted successfully"}
