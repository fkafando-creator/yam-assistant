"""Unités de security.py : rate limiter et sessions signées."""
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).parent.parent))

from security import RateLimiter, new_session, verify_session


def test_rate_limiter_429_au_dela_de_la_limite():
    rl = RateLimiter()
    for _ in range(5):
        rl.check("ip1", limit=5)
    with pytest.raises(HTTPException) as exc:
        rl.check("ip1", limit=5)
    assert exc.value.status_code == 429


def test_rate_limiter_cles_independantes():
    rl = RateLimiter()
    for _ in range(5):
        rl.check("ip1", limit=5)
    rl.check("ip2", limit=5)  # une autre IP n'est pas affectée


def test_session_valide_et_signature():
    s = new_session()
    assert verify_session(s["token"]) == s["user_id"]
    assert s["user_id"].startswith("web-")


def test_session_alteree_rejetee():
    s = new_session()
    assert verify_session(s["token"][:-2] + "ff") is None
    assert verify_session("web-autre." + s["token"].split(".")[1]) is None
    assert verify_session("") is None
