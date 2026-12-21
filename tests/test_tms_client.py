import httpx
import pytest

from app.tms.client import RateLimiter, TMSClient, TMSUnavailable, TMSValidationError, make_idempotency_key
from app.tms.fake import FakeTMS

NDR = {"ndr_id": "N1", "awb": "AWB1", "brand": "boAt", "reason_code": "CUSTOMER_NOT_REACHABLE", "payment_mode": "COD",
       "cod_amount": 499, "customer": {"name": "A B", "phone": "9000000000", "preferred_language": "en"},
       "address": {"line1": "1, X Road", "city": "Pune", "pincode": "411001"}, "items": [{"name": "Kurta"}]}


def client(fake: FakeTMS, **kw) -> TMSClient:
    return TMSClient("k", "http://fake", http=httpx.Client(transport=fake.transport()), sleep=lambda s: None,
                     limiter=RateLimiter(10_000, sleep=lambda s: None), **kw)


def tomorrow():
    from app.agent.dates import allowed_dates
    return allowed_dates()[1].isoformat()


def test_lost_responses_never_double_book():
    # Every write is applied but its response is lost 90% of the time.
    for seed in range(30):
        fake = FakeTMS([NDR], p_lost=0.9, seed=seed)
        c = client(fake, max_attempts=10)
        res = c.schedule_reattempt("AWB1", tomorrow(), "evening")
        assert fake.count("reattempt") == 1
        assert fake.ships["AWB1"]["next_attempt"] == {"date": tomorrow(), "slot": "evening"}
        assert res.idempotency_key.startswith("ndr-reattempt-")


def test_retries_5xx_and_429_then_succeeds():
    fake = FakeTMS([NDR], p500=0.5, p429=0.2, seed=3)
    c = client(fake, max_attempts=12)
    c.update_address("AWB1", "Flat 2, Y Road", "SBI ATM", "Pune", "411021")
    assert fake.count("address") == 1


def test_same_key_is_deduped_by_tms():
    fake = FakeTMS([NDR])
    c = client(fake)
    c.switch_to_prepaid("AWB1")
    c.switch_to_prepaid("AWB1")
    assert fake.count("payment-mode") == 1


def test_idempotency_key_is_deterministic_and_payload_sensitive():
    a = make_idempotency_key("k", "AWB1", "reattempt", {"date": "2026-12-22", "slot": "evening"})
    b = make_idempotency_key("k", "AWB1", "reattempt", {"slot": "evening", "date": "2026-12-22"})
    c = make_idempotency_key("k", "AWB1", "reattempt", {"date": "2026-12-23", "slot": "evening"})
    assert a == b != c


def test_validation_errors_are_not_retried():
    fake = FakeTMS([NDR])
    c = client(fake)
    with pytest.raises(TMSValidationError) as e:
        c.update_address("AWB1", "x", "y", "Pune", "41102")
    assert e.value.code == "BAD_PINCODE"
    assert sum(1 for m, p in fake.requests if m == "POST") == 1


def test_gives_up_after_max_attempts():
    fake = FakeTMS([NDR], p500=1.0)
    c = client(fake, max_attempts=3)
    with pytest.raises(TMSUnavailable):
        c.get_shipment("AWB1")


def test_pagination_walks_every_page():
    ndrs = [dict(NDR, ndr_id=f"N{i}", awb=f"AWB{i}") for i in range(123)]
    fake = FakeTMS(ndrs, p500=0.2, seed=1)
    c = client(fake, max_attempts=10)
    got = [n["awb"] for n in c.iter_ndrs("open")]
    assert len(got) == 123 and len(set(got)) == 123


def test_rate_limiter_spaces_calls():
    clock = [0.0]
    slept = []
    lim = RateLimiter(3, 60, clock=lambda: clock[0], sleep=lambda s: (slept.append(s), clock.__setitem__(0, clock[0] + s)))
    for _ in range(4):
        lim.acquire()
    assert slept and slept[0] >= 59


def test_retry_after_blocks_limiter():
    clock = [0.0]
    lim = RateLimiter(100, 60, clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
    lim.block_for(5)
    waited = lim.acquire()
    assert waited >= 5
