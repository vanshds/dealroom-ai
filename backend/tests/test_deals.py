import pytest

from app.core.exceptions import NotFoundError
from app.schemas.company import CompanyCreate
from app.schemas.deal import DealCreate, DealUpdate
from app.services import company_service, deal_service


def _new_company(db_session, name: str, ticker: str | None = None) -> int:
    company = company_service.create_company(
        db_session,
        CompanyCreate(legal_name=name, ticker=ticker, country="US", currency="USD", is_public=True),
    )
    return company.id


def test_deal_crud_and_company_linking(db_session) -> None:
    _, total_before = deal_service.list_deals(db_session)
    buyer_id = _new_company(db_session, "Buyer Co.", "BUYR")
    target_id = _new_company(db_session, "Target Co.", "TARG")

    deal = deal_service.create_deal(
        db_session,
        DealCreate(
            name="Acquisition of Target Co.",
            deal_type="buy_side",
            buyer_company_id=buyer_id,
            target_company_id=target_id,
            status="draft",
            description="Initial draft",
        ),
    )

    assert deal.id is not None
    assert deal.buyer_company_id == buyer_id
    assert deal.target_company_id == target_id
    assert deal.name == "Acquisition of Target Co."

    listed, total = deal_service.list_deals(db_session)
    assert total == total_before + 1
    assert listed[0].id == deal.id

    fetched = deal_service.get_deal(db_session, deal.id)
    assert fetched.name == deal.name

    updated = deal_service.update_deal(
        db_session,
        deal.id,
        DealUpdate(name="Updated Target Co.", status="active", description="Refined"),
    )
    assert updated.name == "Updated Target Co."
    assert updated.status == "active"
    assert updated.description == "Refined"

    with pytest.raises(NotFoundError):
        deal_service.get_deal(db_session, 999_999_999)


def test_deal_validation_rejects_invalid_company_pair(db_session) -> None:
    buyer_id = _new_company(db_session, "Buyer Co. 2", "BUYR2")
    target_id = _new_company(db_session, "Target Co. 2", "TARG2")

    with pytest.raises(ValueError):
        deal_service.create_deal(
            db_session,
            DealCreate(
                name="Same company",
                deal_type="buy_side",
                buyer_company_id=buyer_id,
                target_company_id=buyer_id,
                status="draft",
            ),
        )

    with pytest.raises(ValueError):
        deal_service.create_deal(
            db_session,
            DealCreate(
                name="Missing buyer",
                deal_type="buy_side",
                buyer_company_id=0,
                target_company_id=target_id,
                status="draft",
            ),
        )
