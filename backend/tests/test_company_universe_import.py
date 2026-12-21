from pathlib import Path

from app.services.company_universe_import import import_company_universe


def write_snapshot(path: Path, rows: str) -> None:
    path.write_text(
        "source,source_company_id,legal_name,ticker,exchange,country,sector,industry,website,currency,is_public\n"
        + rows,
        encoding="utf-8",
    )


def test_import_inserts_valid_rows_and_is_idempotent(db_session, tmp_path: Path) -> None:
    source_path = tmp_path / "companies.csv"
    write_snapshot(
        source_path,
        "test-source,1001,Alpha Import Co.,ALPHA,NYSE,US,Industrials,Industrial Machinery,,USD,true\n",
    )

    first = import_company_universe(db_session, source_path, remove_demo=False)
    second = import_company_universe(db_session, source_path, remove_demo=False)

    assert first.inserted == 1
    assert second.inserted == 0
    assert second.unchanged == 1


def test_import_rejects_invalid_required_data_and_duplicate_identity(db_session, tmp_path: Path) -> None:
    source_path = tmp_path / "companies.csv"
    write_snapshot(
        source_path,
        "test-source,1002,Valid Import Co.,VALID,NASDAQ,US,Technology,Software,,USD,true\n"
        "test-source,1002,Duplicate Import Co.,DUP,NYSE,US,Technology,Software,,USD,true\n"
        "test-source,1003,,EMPTY,NYSE,US,Technology,Software,,USD,true\n"
        "test-source,1004,Bad Country Co.,BAD,NYSE,USA,Technology,Software,,USD,true\n",
    )

    report = import_company_universe(db_session, source_path, remove_demo=False)

    assert report.source_rows == 4
    assert report.inserted == 1
    assert report.invalid == 2
    assert report.duplicates == 1
    assert report.errors


def test_import_uses_source_identifier_for_existing_company(db_session, tmp_path: Path) -> None:
    source_path = tmp_path / "companies.csv"
    write_snapshot(
        source_path,
        "test-source,1005,Source Identity Co.,IDENT,NYSE,US,Financials,Banks,,USD,true\n",
    )
    first = import_company_universe(db_session, source_path, remove_demo=False)
    source_path.write_text(
        source_path.read_text(encoding="utf-8").replace("Source Identity Co.", "Renamed Identity Co."),
        encoding="utf-8",
    )

    second = import_company_universe(db_session, source_path, remove_demo=False)

    assert first.inserted == 1
    assert second.updated == 1
