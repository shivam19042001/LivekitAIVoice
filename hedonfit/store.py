"""Storage. SupabaseStore for real use, MemoryStore for tests and trying the dashboard.

Tables: appointments, calls, contacts, settings (hedonfit_<name> in Supabase).
"""

import os

LIVE = ("booked", "confirmed", "visited")  # statuses that occupy a seat in a slot


class SlotTaken(Exception):
    pass


def _key(table: str) -> str:
    return "key" if table == "settings" else "id"


class MemoryStore:
    def __init__(self):
        self.tables: dict = {}

    def _rows(self, table: str) -> dict:
        return self.tables.setdefault(table, {})

    def _check_seat(self, table: str, row: dict) -> None:
        def seat(r):
            if r.get("status") in LIVE and not r.get("hidden"):
                return r.get("date"), r.get("time"), r.get("seat", 0)

        if table != "appointments" or not seat(row):
            return
        if any(o["id"] != row["id"] and seat(o) == seat(row) for o in self._rows(table).values()):
            raise SlotTaken()

    async def insert(self, table: str, row: dict) -> None:
        self._check_seat(table, row)
        self._rows(table)[row[_key(table)]] = dict(row)

    async def get(self, table: str, key: str):
        row = self._rows(table).get(key)
        return dict(row) if row else None

    async def find(self, table: str, since: tuple = None, **equals) -> list:
        return [dict(r) for r in self._rows(table).values()
                if all(r.get(k) == v for k, v in equals.items())
                and (not since or (r.get(since[0]) or "") >= since[1])]

    async def update(self, table: str, key: str, fields: dict, expect: dict = None) -> bool:
        """With expect, only change the row if those fields still hold those values."""
        row = self._rows(table).get(key)
        if not row or any(row.get(k) != v for k, v in (expect or {}).items()):
            return False
        new = {**row, **fields}
        self._check_seat(table, new)
        self._rows(table)[key] = new
        return True

    async def delete(self, table: str, key: str) -> None:
        self._rows(table).pop(key, None)


class SupabaseStore:
    async def _table(self, table: str):
        from db import _adb
        return (await _adb()).table(f"hedonfit_{table}")

    async def insert(self, table: str, row: dict) -> None:
        try:
            await (await self._table(table)).insert(row).execute()
        except Exception as exc:
            _raise_if_slot_taken(exc)
            raise

    async def get(self, table: str, key: str):
        res = await (await self._table(table)).select("*").eq(_key(table), key).limit(1).execute()
        return res.data[0] if res.data else None

    async def find(self, table: str, since: tuple = None, **equals) -> list:
        out, page = [], 0
        while True:  # Supabase returns at most 1000 rows a request
            query = (await self._table(table)).select("*")
            for column, value in equals.items():
                query = query.eq(column, value)
            if since:
                query = query.gte(*since)
            res = await query.order(_key(table)).range(page * 1000, page * 1000 + 999).execute()
            out += res.data or []
            if len(res.data or []) < 1000:
                return out
            page += 1

    async def update(self, table: str, key: str, fields: dict, expect: dict = None) -> bool:
        query = (await self._table(table)).update(fields).eq(_key(table), key)
        for column, value in (expect or {}).items():
            query = query.eq(column, value)
        try:
            res = await query.execute()
        except Exception as exc:
            _raise_if_slot_taken(exc)
            raise
        return bool(res.data)

    async def delete(self, table: str, key: str) -> None:
        await (await self._table(table)).delete().eq(_key(table), key).execute()


def _raise_if_slot_taken(exc: Exception) -> None:
    if "hedonfit_one_booking_per_seat" in str(exc):
        raise SlotTaken() from exc


_memory = MemoryStore()


def make_store():
    """HEDONFIT_STORE=memory keeps everything in this process: nothing is saved."""
    return _memory if os.getenv("HEDONFIT_STORE") == "memory" else SupabaseStore()


async def get_value(store, key: str, default=None):
    row = await store.get("settings", key)
    return row["value"] if row else default


async def set_value(store, key: str, value) -> None:
    if not await store.update("settings", key, {"value": value}):
        await store.insert("settings", {"key": key, "value": value})
