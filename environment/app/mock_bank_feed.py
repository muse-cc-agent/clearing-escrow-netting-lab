# SPDX-License-Identifier: MIT
"""Deterministic offline bank settlement file generator (MockBankFeed)."""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import BankSettlementLine
from app.money import to_minor_decimal, validate_currency


def serialize_bank_csv(lines: list[BankSettlementLine]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        ["bank_line_id", "entry_type", "reference_id", "currency", "amount_minor", "value_date"]
    )
    for line in lines:
        writer.writerow(
            [
                line.bank_line_id,
                line.entry_type,
                line.reference_id,
                line.currency,
                str(line.amount_minor),
                line.value_date.isoformat(),
            ]
        )
    return buf.getvalue()


def parse_bank_csv(csv_text: str) -> list[BankSettlementLine]:
    reader = csv.DictReader(io.StringIO(csv_text))
    lines: list[BankSettlementLine] = []
    for row in reader:
        lines.append(
            BankSettlementLine(
                bank_line_id=row["bank_line_id"].strip(),
                entry_type=row["entry_type"].strip(),
                reference_id=row["reference_id"].strip(),
                currency=validate_currency(row["currency"]),
                amount_minor=to_minor_decimal(row["amount_minor"]),
                value_date=date.fromisoformat(row["value_date"].strip()),
            )
        )
    return lines


class MockBankFeed:
    """Offline settlement feed reading committed clearing entities from PostgreSQL."""

    @staticmethod
    def build_settlement_lines(
        session: Session,
        *,
        value_date: date,
        currency: str | None = None,
        include_captures: bool = True,
        include_payouts: bool = True,
        include_chargebacks: bool = True,
        limit_captures: int | None = None,
    ) -> list[BankSettlementLine]:
        lines: list[BankSettlementLine] = []
        seq = 1
        ccy_filter = validate_currency(currency) if currency else None
        date_tag = value_date.strftime("%Y%m%d")

        if include_captures:
            sql = """
                SELECT order_id, currency, gross_minor
                FROM orders
                WHERE (CAST(:ccy AS CHAR(3)) IS NULL OR currency = :ccy)
                ORDER BY order_id ASC
            """
            if limit_captures is not None:
                sql += f" LIMIT {int(limit_captures)}"
            for row in session.execute(text(sql), {"ccy": ccy_filter}).mappings().all():
                lines.append(
                    BankSettlementLine(
                        bank_line_id=f"BNK-CAP-{date_tag}-{seq:06d}",
                        entry_type="CAPTURE_SETTLED",
                        reference_id=row["order_id"],
                        currency=str(row["currency"]).strip(),
                        amount_minor=Decimal(row["gross_minor"]),
                        value_date=value_date,
                    )
                )
                seq += 1

        if include_payouts:
            rows = session.execute(
                text(
                    """
                    SELECT payout_ref, currency, amount_minor
                    FROM payout_instructions
                    WHERE status = 'SENT_TO_BANK'
                      AND (CAST(:ccy AS CHAR(3)) IS NULL OR currency = :ccy)
                    ORDER BY payout_ref ASC
                    """
                ),
                {"ccy": ccy_filter},
            ).mappings().all()
            for row in rows:
                lines.append(
                    BankSettlementLine(
                        bank_line_id=f"BNK-PAY-{date_tag}-{seq:06d}",
                        entry_type="PAYOUT_SETTLED",
                        reference_id=row["payout_ref"],
                        currency=str(row["currency"]).strip(),
                        amount_minor=Decimal(row["amount_minor"]),
                        value_date=value_date,
                    )
                )
                seq += 1

        if include_chargebacks:
            rows = session.execute(
                text(
                    """
                    SELECT dispute_id, currency, principal_minor
                    FROM chargebacks
                    WHERE (CAST(:ccy AS CHAR(3)) IS NULL OR currency = :ccy)
                    ORDER BY dispute_id ASC
                    """
                ),
                {"ccy": ccy_filter},
            ).mappings().all()
            for row in rows:
                lines.append(
                    BankSettlementLine(
                        bank_line_id=f"BNK-CBK-{date_tag}-{seq:06d}",
                        entry_type="CHARGEBACK_SETTLED",
                        reference_id=row["dispute_id"],
                        currency=str(row["currency"]).strip(),
                        amount_minor=Decimal(row["principal_minor"]),
                        value_date=value_date,
                    )
                )
                seq += 1

        return lines
