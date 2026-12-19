"""Automated tests for theme review CRUD, quote lookup adapters, batch add, and Longbridge push."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pandas as pd

import backend.services.quote_lookup_service as ql_mod
import livermore_sync
from backend.main import create_app


class _FakeResp:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        return self._payload


def test_theme_crud_archive_and_delete(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "themes.db", seed_csv=False)
    client = TestClient(app)

    # Create CN and US themes with the same name -> both allowed via UNIQUE(name, market)
    r_cn = client.post("/api/themes", json={"name": "AI算力", "market": "CN", "description": "国产算力链"})
    assert r_cn.status_code == 201
    cn_theme = r_cn.json()
    assert cn_theme["market"] == "CN"
    assert cn_theme["is_archived"] is False

    r_us = client.post("/api/themes", json={"name": "AI算力", "market": "US", "description": "US Infra"})
    assert r_us.status_code == 201

    # Duplicate in same market -> 409
    r_dup = client.post("/api/themes", json={"name": "AI算力", "market": "CN"})
    assert r_dup.status_code == 409

    # Rename and archive
    r_patch = client.patch(
        f"/api/themes/{cn_theme['id']}",
        json={"name": "华为昇腾", "description": "核心整机与芯片", "is_archived": True},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["name"] == "华为昇腾"
    assert r_patch.json()["is_archived"] is True

    # Default list excludes archived
    active_cn = client.get("/api/themes?market=CN").json()
    assert active_cn == []

    all_cn = client.get("/api/themes?market=CN&include_archived=true").json()
    assert len(all_cn) == 1
    assert all_cn[0]["id"] == cn_theme["id"]

    # Unarchive & delete
    assert client.patch(f"/api/themes/{cn_theme['id']}", json={"is_archived": False}).status_code == 200
    assert client.delete(f"/api/themes/{cn_theme['id']}").status_code == 200
    assert client.get(f"/api/themes/{cn_theme['id']}/stocks").status_code == 404


def test_quote_lookup_adapters_and_strict_validation(tmp_path: Path, monkeypatch) -> None:
    ql_mod._LOOKUP_CACHE.clear()

    # Fake Tencent/Eastmoney session
    class _FakeSession:
        def __init__(self, handler) -> None:
            self._handler = handler

        def get(self, url: str, params=None, timeout=8):
            return self._handler(url, params)

    def cn_handler(url: str, params: dict) -> _FakeResp:
        if "newfqkline" in url:
            param_val = params["param"]
            if param_val.startswith("sh600519"):
                return _FakeResp(
                    200,
                    {
                        "code": 0,
                        "data": {
                            "sh600519": {
                                "qt": {"sh600519": ["1", "贵州茅台", "600519", "1500.0"]},
                                "qfqday": [["2026-12-16", "1490", "1500", "1510", "1485", "10000"]],
                            }
                        },
                    },
                )
            if param_val.startswith("sz300750"):
                # Simulate Tencent empty so Eastmoney fallback handles it
                return _FakeResp(500, {})
            return _FakeResp(200, {"code": 0, "data": {"sh609999": []}})

        if "kline/get" in url:
            if params["secid"] == "0.300750":
                return _FakeResp(
                    200,
                    {
                        "data": {
                            "code": "300750",
                            "name": "宁德时代",
                            "klines": ["2026-12-16,250,255,258,248,50000,1000000"],
                        }
                    },
                )
            return _FakeResp(200, {"data": None})
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(
        ql_mod.ashare_screener,
        "_create_session",
        lambda referer=None: _FakeSession(cn_handler),
    )

    def fake_tv_post(url: str, json=None, headers=None, timeout=10):
        ticker = json["filter"][0]["right"]
        if ticker == "NVDA":
            return _FakeResp(
                200,
                {"data": [{"s": "NASDAQ:NVDA", "d": ["NVDA", "NVIDIA Corporation", "NASDAQ", 130.0]}]},
            )
        return _FakeResp(200, {"data": []})

    monkeypatch.setattr(ql_mod.requests, "post", fake_tv_post)

    class _FakeTicker:
        def __init__(self, sym: str) -> None:
            self.sym = sym

        def history(self, period: str = "5d") -> pd.DataFrame:
            if self.sym == "BRK-B":
                return pd.DataFrame({"Close": [500.0]})
            return pd.DataFrame()

        @property
        def info(self) -> dict[str, str]:
            return {"shortName": "Berkshire Hathaway Inc."} if self.sym == "BRK-B" else {}

    monkeypatch.setattr(ql_mod.livermore_sync, "yf", SimpleNamespace(Ticker=_FakeTicker))

    app = create_app(db_path=tmp_path / "lookup.db", seed_csv=False)
    client = TestClient(app)

    # CN primary (Tencent)
    res_maotai = client.get("/api/stocks/lookup?symbol=600519&market=CN")
    assert res_maotai.status_code == 200
    assert res_maotai.json()["symbol"] == "600519.SH"
    assert res_maotai.json()["name"] == "贵州茅台"
    assert res_maotai.json()["source"] == "腾讯财经"
    assert res_maotai.json()["eastmoney_url"] == "https://quote.eastmoney.com/sh600519.html"

    # CN fallback (Eastmoney)
    res_catl = client.get("/api/stocks/lookup?symbol=sz300750&market=CN")
    assert res_catl.status_code == 200
    assert res_catl.json()["symbol"] == "300750.SZ"
    assert res_catl.json()["name"] == "宁德时代"
    assert res_catl.json()["source"] == "东方财富"

    # CN nonexistent / wrong suffix -> 400
    assert client.get("/api/stocks/lookup?symbol=609999&market=CN").status_code == 400
    assert client.get("/api/stocks/lookup?symbol=600519.SZ&market=CN").status_code == 400

    # US primary (TradingView)
    res_nvda = client.get("/api/stocks/lookup?symbol=nvda&market=US")
    assert res_nvda.status_code == 200
    assert res_nvda.json()["symbol"] == "NVDA.US"
    assert res_nvda.json()["name"] == "NVIDIA Corporation"
    assert res_nvda.json()["source"] == "TradingView"

    # US fallback (yfinance)
    res_brk = client.get("/api/stocks/lookup?symbol=BRK-B&market=US")
    assert res_brk.status_code == 200
    assert res_brk.json()["symbol"] == "BRK.B.US"
    assert res_brk.json()["name"] == "Berkshire Hathaway Inc."
    assert res_brk.json()["source"] == "yfinance"

    # US nonexistent -> 400
    assert client.get("/api/stocks/lookup?symbol=NOPE99&market=US").status_code == 400


def test_stock_themes_many_to_many_filter_inline_edit_and_batch(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "backend.main.lookup_stock",
        lambda raw_symbol, market: {
            "symbol": "600519.SH" if "600519" in raw_symbol else "300750.SZ",
            "name": "贵州茅台" if "600519" in raw_symbol else "宁德时代",
            "market": market,
            "source": "Mock",
            "eastmoney_url": (
                "https://quote.eastmoney.com/sh600519.html"
                if "600519" in raw_symbol
                else "https://quote.eastmoney.com/sz300750.html"
            ),
        },
    )

    app = create_app(db_path=tmp_path / "m2m.db", seed_csv=False)
    client = TestClient(app)

    t1 = client.post("/api/themes", json={"name": "白酒消费", "market": "CN"}).json()
    t2 = client.post("/api/themes", json={"name": "核心资产", "market": "CN"}).json()

    # Add 600519 to t1 and t2 with independent tags
    r1 = client.post(
        f"/api/themes/{t1['id']}/stocks",
        json={
            "symbol": "600519",
            "relevance": "核心正宗",
            "character": "趋势中军",
            "recognition": "老龙头",
            "core_logic": "高端白酒绝对龙头",
        },
    )
    assert r1.status_code == 201
    link1 = r1.json()
    assert link1["eastmoney_url"] == "https://quote.eastmoney.com/sh600519.html"

    # Duplicate add to t1 -> 409
    assert client.post(f"/api/themes/{t1['id']}/stocks", json={"symbol": "600519"}).status_code == 409

    # Add to t2
    r2 = client.post(
        f"/api/themes/{t2['id']}/stocks",
        json={"symbol": "600519.SH", "relevance": "产业链受益", "core_logic": "权重定海神针"},
    )
    assert r2.status_code == 201
    assert [t["name"] for t in r2.json()["other_themes"]] == ["白酒消费"]

    # Batch add from screener (includes duplicate 600519 + new 300750)
    batch_res = client.post(
        f"/api/themes/{t1['id']}/stocks/batch",
        json={
            "items": [
                {"symbol": "600519", "name": "贵州茅台"},
                {"symbol": "300750", "name": "宁德时代", "relevance": "核心正宗", "character": "20cm弹性"},
            ]
        },
    )
    assert batch_res.status_code == 200
    assert batch_res.json()["added_count"] == 1
    assert batch_res.json()["skipped_count"] == 1
    assert batch_res.json()["skipped_symbols"] == ["600519.SH"]

    # Filter by character
    filtered = client.get(f"/api/themes/{t1['id']}/stocks?character=20cm弹性").json()
    assert len(filtered) == 1
    assert filtered[0]["symbol"] == "300750.SZ"

    # Inline PATCH update (clear recognition to None while keeping character)
    patched = client.patch(
        f"/api/themes/{t1['id']}/stocks/{link1['id']}",
        json={"recognition": None, "core_logic": "现金流极其充沛"},
    )
    assert patched.status_code == 200
    assert patched.json()["recognition"] is None
    assert patched.json()["character"] == "趋势中军"
    assert patched.json()["core_logic"] == "现金流极其充沛"

    # Remove from t1
    assert client.delete(f"/api/themes/{t1['id']}/stocks/{link1['id']}").status_code == 200
    assert len(client.get(f"/api/themes/{t1['id']}/stocks").json()) == 1


def test_push_us_theme_to_longbridge_direct_and_partial_fallback(tmp_path: Path, monkeypatch) -> None:
    class _FakeOpenApiException(Exception):
        def __init__(self, message: str, code: int = 400, kind=None) -> None:
            super().__init__(message)
            self.message = message
            self.code = code
            self.kind = kind

    class _FakeModes:
        Add = "Add"
        Remove = "Remove"
        Replace = "Replace"

    state = {"groups": []}

    class _FakeQuoteContext:
        def __init__(self, config) -> None:
            self.config = config

        def watchlist(self):
            return [
                SimpleNamespace(
                    id=g["id"],
                    name=g["name"],
                    securities=[SimpleNamespace(symbol=s) for s in g["securities"]],
                )
                for g in state["groups"]
            ]

        def create_watchlist_group(self, name: str, securities=None) -> int:
            secs = list(securities or [])
            if "BAD.US" in secs:
                raise _FakeOpenApiException("invalid security BAD.US", code=4001)
            new_id = len(state["groups"]) + 100
            state["groups"].append({"id": new_id, "name": name, "securities": secs})
            return new_id

        def update_watchlist_group(self, id: int, name=None, securities=None, mode=None) -> None:
            grp = next(g for g in state["groups"] if g["id"] == id)
            secs = list(securities or [])
            if mode == _FakeModes.Remove:
                grp["securities"] = [s for s in grp["securities"] if s not in secs]
            elif mode == _FakeModes.Replace:
                if "BAD.US" in secs:
                    raise _FakeOpenApiException("invalid security BAD.US", code=4001)
                grp["securities"] = secs
            elif mode == _FakeModes.Add:
                if "BAD.US" in secs:
                    raise _FakeOpenApiException("invalid security BAD.US", code=4001)
                for s in secs:
                    if s not in grp["securities"]:
                        grp["securities"].append(s)

    monkeypatch.setattr(livermore_sync, "OpenApiException", _FakeOpenApiException)
    monkeypatch.setattr(livermore_sync, "SecuritiesUpdateMode", _FakeModes)
    monkeypatch.setattr(livermore_sync, "QuoteContext", _FakeQuoteContext)
    monkeypatch.setattr(livermore_sync, "init_longbridge_config", lambda: object())

    monkeypatch.setattr(
        "backend.main.lookup_stock",
        lambda raw_symbol, market: {
            "symbol": f"{raw_symbol.upper().replace('.US', '')}.US",
            "name": raw_symbol.upper(),
            "market": market,
            "source": "Mock",
            "eastmoney_url": None,
        },
    )

    app = create_app(db_path=tmp_path / "lb_theme.db", seed_csv=False)
    client = TestClient(app)

    cn_theme = client.post("/api/themes", json={"name": "低空经济", "market": "CN"}).json()
    assert client.post(f"/api/themes/{cn_theme['id']}/push-longbridge").status_code == 400

    us_theme = client.post("/api/themes", json={"name": "量子计算", "market": "US"}).json()
    client.post(f"/api/themes/{us_theme['id']}/stocks", json={"symbol": "IONQ"})
    client.post(f"/api/themes/{us_theme['id']}/stocks", json={"symbol": "RGTI"})

    # 1. Initial push creates 【动态复盘】
    push1 = client.post(f"/api/themes/{us_theme['id']}/push-longbridge")
    assert push1.status_code == 200
    d1 = push1.json()
    assert d1["group_name"] == "【动态复盘】"
    assert d1["action"] == "created"
    assert d1["success_count"] == 2
    assert d1["failed_count"] == 0
    assert state["groups"][0]["name"] == "【动态复盘】"
    assert set(state["groups"][0]["securities"]) == {"IONQ.US", "RGTI.US"}

    # 2. Add a bad symbol and test partial failure fallback
    client.post(f"/api/themes/{us_theme['id']}/stocks", json={"symbol": "BAD"})
    push2 = client.post(f"/api/themes/{us_theme['id']}/push-longbridge")
    assert push2.status_code == 200
    d2 = push2.json()
    assert d2["action"] == "partial"
    assert d2["success_count"] == 2
    assert d2["failed_count"] == 1
    assert d2["failed_symbols"][0]["symbol"] == "BAD.US"
    assert set(state["groups"][0]["securities"]) == {"IONQ.US", "RGTI.US"}


def test_theme_import_json_preview_merge_and_validation(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "import_json.db", seed_csv=False)
    client = TestClient(app)

    fenced_json = """```json
{
  "version": "1.0",
  "market": "CN",
  "themes": [
    {
      "name": "固态电池",
      "description": "半固态与全固态核心链",
      "stocks": [
        {
          "symbol": "sz300750",
          "name": "宁德时代",
          "sub_theme": "硫化物电解质",
          "relevance": "核心正宗",
          "character": "趋势中军",
          "recognition": "核心前排",
          "core_logic": "硫化物中试线领先"
        },
        {
          "symbol": "600519",
          "name": "贵州茅台",
          "relevance": "胡编标签",
          "core_logic": "测试非标枚举降级"
        },
        {
          "symbol": "600519.SZ",
          "name": "错误后缀"
        }
      ]
    }
  ]
}
```"""

    # 1. Dry-run preview must not create DB records
    preview = client.post(
        "/api/themes/import",
        json={"content": fenced_json, "market": "CN", "format": "auto", "dry_run": True},
    )
    assert preview.status_code == 200
    pdata = preview.json()
    assert pdata["detected_format"] == "json"
    assert pdata["dry_run"] is True
    assert pdata["created_themes"] == 1
    assert pdata["added_stocks"] == 2
    assert pdata["error_count"] == 1
    assert len(pdata["themes"][0]["warnings"]) == 1
    assert client.get("/api/themes?market=CN").json() == []

    # 2. Commit import
    commit = client.post(
        "/api/themes/import",
        json={"content": fenced_json, "market": "CN", "format": "auto", "dry_run": False},
    )
    assert commit.status_code == 200
    cdata = commit.json()
    assert cdata["dry_run"] is False
    assert cdata["created_themes"] == 1
    assert cdata["added_stocks"] == 2
    theme_id = cdata["last_theme_id"]
    assert theme_id is not None

    stocks = client.get(f"/api/themes/{theme_id}/stocks").json()
    by_sym = {s["symbol"]: s for s in stocks}
    assert set(by_sym.keys()) == {"300750.SZ", "600519.SH"}
    assert by_sym["300750.SZ"]["relevance"] == "核心正宗"
    assert by_sym["300750.SZ"]["sub_theme"] == "硫化物电解质"
    assert by_sym["600519.SH"]["relevance"] is None
    assert by_sym["600519.SH"]["sub_theme"] == ""

    # Search by sub_theme
    sub_hits = client.get(f"/api/themes/{theme_id}/stocks?search=硫化物").json()
    assert [s["symbol"] for s in sub_hits] == ["300750.SZ"]

    # 3. Duplicate skip policy
    skip_res = client.post(
        "/api/themes/import",
        json={
            "content": '{"name":"固态电池","stocks":[{"symbol":"300750","name":"宁德时代","core_logic":"新逻辑"}]}',
            "market": "CN",
            "on_duplicate": "skip",
            "dry_run": False,
        },
    ).json()
    assert skip_res["merged_themes"] == 1
    assert skip_res["skipped_stocks"] == 1
    assert skip_res["updated_stocks"] == 0

    # 4. Duplicate update policy
    upd_res = client.post(
        "/api/themes/import",
        json={
            "content": '{"name":"固态电池","stocks":[{"symbol":"300750","name":"宁德时代","core_logic":"更新后的实锤逻辑"}]}',
            "market": "CN",
            "on_duplicate": "update",
            "dry_run": False,
        },
    ).json()
    assert upd_res["updated_stocks"] == 1
    refreshed = client.get(f"/api/themes/{theme_id}/stocks?search=300750").json()
    assert refreshed[0]["core_logic"] == "更新后的实锤逻辑"
    assert refreshed[0]["relevance"] == "核心正宗"


def test_theme_import_text_format_and_errors(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "import_text.db", seed_csv=False)
    client = TestClient(app)

    us_text = """
【量子计算】Quantum hardware leaders
> 离子阱路线
IONQ | IonQ | 离子阱路线领先
> 超导路线
BRK-B | Berkshire | 价值对比观察
"""
    res_us = client.post(
        "/api/themes/import",
        json={"content": us_text, "market": "US", "format": "text", "dry_run": False},
    )
    assert res_us.status_code == 200
    d_us = res_us.json()
    assert d_us["detected_format"] == "text"
    assert d_us["created_themes"] == 1
    assert d_us["added_stocks"] == 2
    us_stocks = client.get(f"/api/themes/{d_us['last_theme_id']}/stocks").json()
    us_by_sym = {s["symbol"]: s for s in us_stocks}
    assert set(us_by_sym.keys()) == {"IONQ.US", "BRK.B.US"}
    assert us_by_sym["IONQ.US"]["sub_theme"] == "离子阱路线"
    assert us_by_sym["BRK.B.US"]["sub_theme"] == "超导路线"

    # Missing header line -> 400
    bad_text = client.post(
        "/api/themes/import",
        json={"content": "600519 | 贵州茅台", "market": "CN", "format": "text", "dry_run": True},
    )
    assert bad_text.status_code == 400

    # Broken JSON -> 400
    bad_json = client.post(
        "/api/themes/import",
        json={"content": "{invalid json", "market": "CN", "format": "json", "dry_run": True},
    )
    assert bad_json.status_code == 400
