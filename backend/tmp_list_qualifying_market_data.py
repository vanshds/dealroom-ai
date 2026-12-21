from app.db.session import SessionLocal
from app.models.company import Company
from app.models.market_data import MarketSnapshot, MarketPrice, SharesOutstandingHistory, Security
from sqlalchemy import select

with SessionLocal() as db:
    snapshot_ids = db.execute(select(MarketSnapshot.company_id).distinct()).scalars().all()
    print('snapshot company ids', snapshot_ids)
    for cid in snapshot_ids:
        c = db.get(Company, cid)
        has_price = db.query(MarketPrice.id).filter_by(company_id=cid).first() is not None
        has_shares = db.query(SharesOutstandingHistory.id).filter_by(company_id=cid).first() is not None
        sec = db.query(Security).filter_by(company_id=cid).first()
        print(cid, c.ticker if c else None, c.legal_name if c else None, 'security', sec.id if sec else None, 'prices', has_price, 'shares', has_shares)
