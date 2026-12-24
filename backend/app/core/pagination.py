"""D4 (RELATORIO_SENIOR.md): cursor de paginação por chave (keyset) — "data
do evento, id" (ex.: `occurred_on, transaction_id`), não por página/offset.
Paginação por offset (`LIMIT/OFFSET`) refaz a varredura das páginas
anteriores a cada chamada e pode pular ou repetir linhas se alguma for
inserida/apagada entre duas páginas; keyset não tem nenhum dos dois
problemas e usa o mesmo índice `(user_id, <coluna de data>)` já criado
para a consulta em si.

O cursor opaco (base64) existe só para não vazar a implementação (a
coluna de ordenação e o formato) no contrato da API — o cliente só precisa
devolver o valor recebido, nunca construí-lo."""

import base64
import uuid
from datetime import date, datetime


class InvalidCursorError(ValueError):
    pass


def _encode(value: str, row_id: uuid.UUID) -> str:
    raw = f"{value}|{row_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def encode_date_cursor(value: date, row_id: uuid.UUID) -> str:
    return _encode(value.isoformat(), row_id)


def encode_datetime_cursor(value: datetime, row_id: uuid.UUID) -> str:
    return _encode(value.isoformat(), row_id)


def _decode_raw(cursor: str) -> tuple[str, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        value_str, id_str = raw.rsplit("|", 1)
        return value_str, uuid.UUID(id_str)
    except (ValueError, UnicodeDecodeError) as exc:
        raise InvalidCursorError("Cursor de paginação inválido.") from exc


def decode_date_cursor(cursor: str) -> tuple[date, uuid.UUID]:
    value_str, row_id = _decode_raw(cursor)
    try:
        return date.fromisoformat(value_str), row_id
    except ValueError as exc:
        raise InvalidCursorError("Cursor de paginação inválido.") from exc


def decode_datetime_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    value_str, row_id = _decode_raw(cursor)
    try:
        return datetime.fromisoformat(value_str), row_id
    except ValueError as exc:
        raise InvalidCursorError("Cursor de paginação inválido.") from exc
