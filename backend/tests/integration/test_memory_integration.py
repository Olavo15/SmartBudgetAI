import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.modules.identity.service import IdentityService
from app.modules.memory.service import MemoryService


@pytest.mark.asyncio
async def test_remember_creates_fact(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("memory-a@example.com", "s3nha-forte", "Teste")
    memory = MemoryService(db_session)

    fact = await memory.remember(user.id, "preference", "limite_alerta", "500.00")

    assert fact.kind == "preference"
    assert fact.key == "limite_alerta"
    assert fact.value == "500.00"
    assert fact.source == "user"


@pytest.mark.asyncio
async def test_remember_same_key_corrects_existing_fact(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("memory-b@example.com", "s3nha-forte", "Teste")
    memory = MemoryService(db_session)

    await memory.remember(user.id, "preference", "limite_alerta", "500.00")
    await memory.remember(user.id, "preference", "limite_alerta", "800.00")

    facts = await memory.list_facts(user.id)
    assert len(facts) == 1
    assert facts[0].value == "800.00"


@pytest.mark.asyncio
async def test_list_facts_scoped_to_user(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user_a = await identity.register("memory-c@example.com", "s3nha-forte", "Teste")
    user_b = await identity.register("memory-d@example.com", "s3nha-forte", "Teste")
    memory = MemoryService(db_session)

    await memory.remember(user_a.id, "fact", "time_favorito", "Flamengo")
    await memory.remember(user_b.id, "fact", "cidade", "Recife")

    facts_a = await memory.list_facts(user_a.id)
    assert len(facts_a) == 1
    assert facts_a[0].key == "time_favorito"


@pytest.mark.asyncio
async def test_forget_deletes_fact(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("memory-e@example.com", "s3nha-forte", "Teste")
    memory = MemoryService(db_session)
    fact = await memory.remember(user.id, "fact", "aniversario", "10/05")

    await memory.forget(user.id, fact.id)

    assert await memory.list_facts(user.id) == []


@pytest.mark.asyncio
async def test_forget_unknown_fact_raises_not_found(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("memory-f@example.com", "s3nha-forte", "Teste")
    memory = MemoryService(db_session)

    with pytest.raises(NotFoundError):
        await memory.forget(user.id, user.id)


@pytest.mark.asyncio
async def test_forget_other_users_fact_raises_forbidden(db_session: AsyncSession):
    identity = IdentityService(db_session)
    owner = await identity.register("memory-g@example.com", "s3nha-forte", "Teste")
    intruder = await identity.register("memory-h@example.com", "s3nha-forte", "Teste")
    memory = MemoryService(db_session)
    fact = await memory.remember(owner.id, "fact", "x", "y")

    with pytest.raises(ForbiddenError):
        await memory.forget(intruder.id, fact.id)
