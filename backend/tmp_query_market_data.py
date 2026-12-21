from app.db.session import SessionLocal
from app.models.company import Company
from app.models.market_data import MarketSnapshot, MarketPrice, SharesOutstandingHistory, Security
from sqlalchemy import func, select
import json

with SessionLocal() as db:
    total = db.scalar(select(func.count()).select_from(Company))
    sec_count = db.scalar(select(func.count()).select_from(Security))
    ms_count = db.scalar(select(func.count()).select_from(MarketSnapshot))
    price_count = db.scalar(select(func.count()).select_from(MarketPrice))
    shares_count = db.scalar(select(func.count()).select_from(SharesOutstandingHistory))
    companies_with_price = db.scalar(select(func.count(func.distinct(MarketPrice.company_id))))
    companies_with_shares = db.scalar(select(func.count(func.distinct(SharesOutstandingHistory.company_id))))
    companies_with_snapshot = db.scalar(select(func.count(func.distinct(MarketSnapshot.company_id))))
    print(json.dumps({
        'total': total,
        'securities': sec_count,
        'market_snapshots': ms_count,
        'prices': price_count,
        'shares': shares_count,
        'companies_with_price': companies_with_price,
        'companies_with_shares': companies_with_shares,
        'companies_with_snapshot': companies_with_snapshot,
    }, default=str))
    print('sample securities', db.execute(select(Company.ticker, Company.legal_name, Company.id).join(Security, Security.company_id == Company.id).order_by(Company.id).limit(20)).all())
    print('sample snapshot companies', db.execute(select(Company.id, Company.ticker, Company.legal_name).join(MarketSnapshot, MarketSnapshot.company_id == Company.id).order_by(Company.id).limit(20)).all())
