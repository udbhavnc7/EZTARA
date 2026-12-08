import base64
import copy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from algosdk import account, encoding, mnemonic, transaction

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import escrow_service  # noqa: E402
import main as api_main  # noqa: E402
import rera_token_create  # noqa: E402


class FakeQuery:
    def __init__(self, store: dict[str, list[dict]], table_name: str):
        self.store = store
        self.table_name = table_name
        self.op = "select"
        self.payload = None
        self.filters = []
        self.order_col = None
        self.order_desc = False
        self.limit_n = None
        self.single_row = False

    def select(self, *_args, **_kwargs):
        self.op = "select"
        return self

    def insert(self, payload):
        self.op = "insert"
        self.payload = payload
        return self

    def update(self, payload):
        self.op = "update"
        self.payload = payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, col, val):
        self.filters.append(("eq", col, val))
        return self

    def neq(self, col, val):
        self.filters.append(("neq", col, val))
        return self

    def in_(self, col, vals):
        self.filters.append(("in", col, set(vals)))
        return self

    def gt(self, col, val):
        self.filters.append(("gt", col, val))
        return self

    def ilike(self, col, pattern):
        self.filters.append(("ilike", col, pattern))
        return self

    def or_(self, expr):
        self.filters.append(("or", expr, None))
        return self

    def order(self, col, desc=False):
        self.order_col = col
        self.order_desc = desc
        return self

    def limit(self, n):
        self.limit_n = n
        return self

    def single(self):
        self.single_row = True
        return self

    def _matches(self, row: dict) -> bool:
        for kind, col, val in self.filters:
            if kind == "eq":
                if row.get(col) != val:
                    return False
            elif kind == "neq":
                if row.get(col) == val:
                    return False
            elif kind == "in":
                if row.get(col) not in val:
                    return False
            elif kind == "gt":
                if str(row.get(col) or "") <= str(val):
                    return False
            elif kind == "ilike":
                needle = str(val).strip("%").lower()
                if needle not in str(row.get(col) or "").lower():
                    return False
            elif kind == "or":
                clauses = [c.strip() for c in col.split(",")]
                ok = False
                for clause in clauses:
                    c_col, _, rest = clause.partition(".")
                    _, _, c_val = rest.partition(".")
                    if str(row.get(c_col)) == c_val:
                        ok = True
                        break
                if not ok:
                    return False
        return True

    def execute(self):
        rows = self.store.setdefault(self.table_name, [])
        if self.op == "insert":
            items = self.payload if isinstance(self.payload, list) else [self.payload]
            inserted = []
            for item in items:
                row = copy.deepcopy(item)
                if self.table_name == "apartment_records" and "flat_id" not in row:
                    row["flat_id"] = f"flat-{len(rows) + 1}"
                elif self.table_name not in ("users", "pan", "rera_records", "rtc_records") and "id" not in row:
                    row["id"] = f"{self.table_name}-{len(rows) + 1}"
                row.setdefault("created_at", "2026-12-08T00:00:00+00:00")
                row.setdefault("updated_at", "2026-12-08T00:00:00+00:00")
                if self.table_name == "buy_requests":
                    row.setdefault("status", "pending")
                if self.table_name == "escrows":
                    row.setdefault("status", "pending")
                    row.setdefault("token_locked", False)
                    row.setdefault("payment_locked", False)
                rows.append(row)
                inserted.append(copy.deepcopy(row))
            return SimpleNamespace(data=inserted[0] if self.single_row else inserted)

        if self.op == "update":
            updated = []
            for row in rows:
                if self._matches(row):
                    row.update(copy.deepcopy(self.payload))
                    updated.append(copy.deepcopy(row))
            return SimpleNamespace(data=updated)

        if self.op == "delete":
            remaining = [r for r in rows if not self._matches(r)]
            self.store[self.table_name] = remaining
            return SimpleNamespace(data=[])

        matched = [copy.deepcopy(r) for r in rows if self._matches(r)]
        if self.order_col:
            matched.sort(key=lambda r: str(r.get(self.order_col) or ""), reverse=self.order_desc)
        if self.limit_n is not None:
            matched = matched[: self.limit_n]

        # Minimal foreign-key enrichment for listings/escrows/requests
        if self.table_name in ("property_listings", "buy_requests", "escrows"):
            for r in matched:
                if self.table_name == "property_listings":
                    r["rera_records"] = next(
                        (x for x in self.store.get("rera_records", []) if x["reraid"] == r.get("rera_id")),
                        None,
                    )
                    r["apartment_records"] = next(
                        (x for x in self.store.get("apartment_records", []) if x["flat_id"] == r.get("flat_id")),
                        None,
                    )
                    r["rtc_records"] = next(
                        (x for x in self.store.get("rtc_records", []) if x["rtc_number"] == r.get("rtc_number")),
                        None,
                    )
                elif self.table_name in ("buy_requests", "escrows"):
                    lid = r.get("listing_id") or r.get("property_id")
                    lst = next((x for x in self.store.get("property_listings", []) if x["id"] == lid), None)
                    if lst:
                        lst_copy = copy.deepcopy(lst)
                        lst_copy["rera_records"] = next(
                            (x for x in self.store.get("rera_records", []) if x["reraid"] == lst.get("rera_id")),
                            None,
                        )
                        lst_copy["apartment_records"] = next(
                            (x for x in self.store.get("apartment_records", []) if x["flat_id"] == lst.get("flat_id")),
                            None,
                        )
                        lst_copy["rtc_records"] = next(
                            (x for x in self.store.get("rtc_records", []) if x["rtc_number"] == lst.get("rtc_number")),
                            None,
                        )
                        r["property_listings"] = lst_copy

        if self.single_row:
            return SimpleNamespace(data=matched[0] if matched else None)
        return SimpleNamespace(data=matched)


class FakeSupabase:
    def __init__(self, seed: dict[str, list[dict]]):
        self.store = seed

    def table(self, name: str):
        return FakeQuery(self.store, name)


class FakeAlgod:
    def __init__(self):
        self.tx_counter = 0

    def suggested_params(self):
        return transaction.SuggestedParams(
            fee=1000,
            first=1000,
            last=2000,
            gh="SGO1GKSzyE7IEPItTxCByw9x8FmnrCDexi9/cOUJOiI=",
            gen="testnet-v1.0",
            flat_fee=True,
        )

    def compile(self, _src):
        return {"result": base64.b64encode(b"\x05\x20\x01\x01\x22").decode("utf-8")}

    def send_transaction(self, _stxn):
        self.tx_counter += 1
        return f"TXID_{self.tx_counter:040d}"

    def send_transactions(self, _stxns):
        self.tx_counter += 1
        return f"GRP_TXID_{self.tx_counter:036d}"

    def send_raw_transaction(self, _b64):
        self.tx_counter += 1
        return f"RAW_TXID_{self.tx_counter:036d}"

    def account_info(self, _addr):
        return {"amount": 5_000_000}

    def account_asset_info(self, _addr, _asset_id):
        return {"asset-holding": {"amount": 1, "is-frozen": False}}


@pytest.fixture
def env(monkeypatch):
    creator_sk, creator_addr = account.generate_account()
    seller_sk, seller_addr = account.generate_account()
    buyer_sk, buyer_addr = account.generate_account()

    seed = {
        "pan": [
            {"pan_number": "ABCDE1234F", "full_name": "Oswin", "dob": "1990-05-15", "email": "oswin@example.com"},
            {"pan_number": "KLMNO9012S", "full_name": "Moneet", "dob": "1992-08-10", "email": "moneet@example.com"},
        ],
        "users": [
            {
                "wallet_address": seller_addr,
                "full_name": "Oswin",
                "pan_number": "ABCDE1234F",
                "email": "oswin@example.com",
                "verified": True,
            },
            {
                "wallet_address": buyer_addr,
                "full_name": "Moneet",
                "pan_number": "KLMNO9012S",
                "email": "moneet@example.com",
                "verified": True,
            },
        ],
        "otp": [],
        "rera_records": [
            {
                "reraid": "PRM/KA/RERA/011",
                "builder_name": "Oswin",
                "builder_pan": "ABCDE1234F",
                "location_district": "Bengaluru Urban",
                "location_taluk": "Bengaluru South",
                "location_village": "Begur",
                "area_sqft": 2000.0,
                "is_token_generated": False,
                "flat_numbers": [101, 102],
                "no_of_flats": 2,
                "encumbrance_status": "clear",
                "flat_name": "Ocean View Residency",
            },
            {
                "reraid": "PRM/KA/RERA/006",
                "builder_name": "Moneet",
                "builder_pan": "KLMNO9012S",
                "location_district": "Bengaluru Urban",
                "location_taluk": "Bengaluru East",
                "location_village": "Marathahalli",
                "area_sqft": 19000.0,
                "is_token_generated": False,
                "flat_numbers": [101],
                "no_of_flats": 1,
                "encumbrance_status": "disputed",
                "flat_name": "Royal Orchid",
            },
        ],
        "rtc_records": [
            {
                "rtc_number": "RTC/KA/BLR/001",
                "owner_name": "Oswin",
                "owner_pan": "ABCDE1234F",
                "owner_wallet": None,
                "location_district": "Bengaluru Rural",
                "location_taluk": "Devanahalli",
                "location_hobli": "Kasaba",
                "location_village": "Bidalur",
                "survey_number": "SRV/BLR/2024/101",
                "land_type": "Residential",
                "area_acres": 1.25,
                "encumbrance_status": "clear",
                "token_id": None,
                "is_token_minted": False,
            }
        ],
        "apartment_records": [],
        "property_listings": [],
        "buy_requests": [],
        "escrows": [],
        "property_ownership_history": [],
    }

    fake_db = FakeSupabase(seed)
    fake_algod = FakeAlgod()

    monkeypatch.setattr(rera_token_create, "supabase", fake_db)
    monkeypatch.setattr(rera_token_create, "algod_client", fake_algod)
    monkeypatch.setattr(rera_token_create, "CREATOR_SK", creator_sk)
    monkeypatch.setattr(rera_token_create, "CREATOR_ADDR", creator_addr)
    monkeypatch.setattr(rera_token_create, "CREATOR_MNEMONIC", mnemonic.from_private_key(creator_sk))
    monkeypatch.setattr(rera_token_create, "_pin_json_to_ipfs", lambda *_args, **_kwargs: "QmTestCid123456")
    asset_seq = {"n": 700000}

    def fake_wait(txid, timeout=10):
        asset_seq["n"] += 1
        return {"asset-index": asset_seq["n"], "confirmed-round": 1}

    monkeypatch.setattr(rera_token_create, "_wait_for_confirmation", fake_wait)

    monkeypatch.setattr(escrow_service, "algod_client", fake_algod)
    monkeypatch.setattr(escrow_service, "CREATOR_SK", creator_sk)
    monkeypatch.setattr(escrow_service, "CREATOR_ADDR", creator_addr)
    monkeypatch.setattr(escrow_service, "_wait_for_confirmation", fake_wait)

    monkeypatch.setattr(api_main, "algod_client", fake_algod)

    client = api_main.app.test_client()
    return {
        "client": client,
        "db": fake_db,
        "seller": seller_addr,
        "seller_sk": seller_sk,
        "buyer": buyer_addr,
        "buyer_sk": buyer_sk,
    }


def test_health(env):
    resp = env["client"].get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_kyc_flow_and_duplicate_pan(env):
    _, new_wallet = account.generate_account()
    # Invalid PAN format
    bad = env["client"].post("/api/kyc/initiate", json={"wallet_address": new_wallet, "pan_number": "INVALID"})
    assert bad.status_code == 400

    # PAN already linked to seller
    dup = env["client"].post("/api/kyc/initiate", json={"wallet_address": new_wallet, "pan_number": "ABCDE1234F"})
    assert dup.status_code == 409

    # Valid unlinked PAN
    env["db"].store["pan"].append(
        {"pan_number": "VWXYZ3456T", "full_name": "Siddharth", "dob": "1988-03-25", "email": "sid@example.com"}
    )
    init = env["client"].post("/api/kyc/initiate", json={"wallet_address": new_wallet, "pan_number": "VWXYZ3456T"})
    assert init.status_code == 200
    otp_code = env["db"].store["otp"][0]["otp_code"]

    ver = env["client"].post(
        "/api/kyc/verify",
        json={"wallet_address": new_wallet, "pan_number": "VWXYZ3456T", "otp_code": otp_code},
    )
    assert ver.status_code == 200
    assert ver.get_json()["verified"] is True


def test_verify_blocks_disputed_and_wrong_owner(env):
    # Wrong owner
    r1 = env["client"].post(
        "/api/verify",
        json={"property_type": "flat", "identifier": "PRM/KA/RERA/011", "seller_wallet": env["buyer"]},
    )
    assert r1.status_code == 403

    # Disputed RERA
    r2 = env["client"].post(
        "/api/verify",
        json={"property_type": "flat", "identifier": "PRM/KA/RERA/006", "seller_wallet": env["buyer"]},
    )
    assert r2.status_code == 400


def test_land_tokenise_and_escrow_full_lifecycle(env, monkeypatch):
    client = env["client"]
    seller = env["seller"]
    buyer = env["buyer"]

    # 1. Verify land via survey number
    v = client.post(
        "/api/verify",
        json={"property_type": "land", "identifier": "SRV/BLR/2024/101", "seller_wallet": seller},
    )
    assert v.status_code == 200
    assert v.get_json()["data"]["rtc_number"] == "RTC/KA/BLR/001"

    # 2. Tokenise land
    t_init = client.post(
        "/api/tokenise",
        json={"property_type": "land", "identifier": "RTC/KA/BLR/001", "seller_wallet": seller, "price": 2.5},
    )
    assert t_init.status_code == 201
    init_data = t_init.get_json()["data"]
    asset_id = init_data["assets"][0]["asset_id"]

    # Sign unsigned opt-in locally
    raw_txn = encoding.msgpack_decode(init_data["unsigned_txns"][0])
    signed_b64 = encoding.msgpack_encode(raw_txn.sign(env["seller_sk"]))

    t_comp = client.post(
        "/api/tokenise-complete",
        json={
            "property_type": "land",
            "seller_wallet": seller,
            "signed_txns": [signed_b64],
            "asset_ids": [asset_id],
            "rtc_number": "RTC/KA/BLR/001",
            "ipfs_hash": init_data["ipfs_hash"],
            "price": 2.5,
            "expiry_days": 7,
        },
    )
    assert t_comp.status_code == 200
    listing_id = t_comp.get_json()["data"]["listing_ids"][0]

    # 3. Ownership check by survey number and ASA ID
    oc1 = client.get("/api/property-owner?query=SRV/BLR/2024/101&type=land")
    assert oc1.status_code == 200
    assert oc1.get_json()["data"]["owner_name"] == "Oswin"
    assert oc1.get_json()["data"]["location"]["city"] == "Bengaluru Rural"

    oc2 = client.get(f"/api/property-owner?query={asset_id}&type=all")
    assert oc2.status_code == 200
    assert oc2.get_json()["data"]["token_id"] == asset_id

    # 4. Buy request validations & creation
    self_buy = client.post(
        "/api/buy-request",
        json={"listing_id": listing_id, "buyer_wallet": seller, "amount": 2.5},
    )
    assert self_buy.status_code == 400

    req1 = client.post(
        "/api/buy-request",
        json={"listing_id": listing_id, "buyer_wallet": buyer, "amount": 2.5},
    )
    assert req1.status_code == 201
    req_id = req1.get_json()["data"][0]["id"]

    # Duplicate buy request blocked
    dup_req = client.post(
        "/api/buy-request",
        json={"listing_id": listing_id, "buyer_wallet": buyer, "amount": 2.5},
    )
    assert dup_req.status_code == 409

    # 5. Accept deal -> creates escrow with token_id (no asset_id column error)
    acc = client.post("/api/accept-deal", json={"request_id": req_id, "seller_wallet": seller})
    assert acc.status_code == 201
    escrow = acc.get_json()["data"][0]
    escrow_id = escrow["id"]
    assert escrow["token_id"] == asset_id

    # 6. Lock token + lock payment -> triggers atomic swap
    tok_tx_res = client.get(f"/api/escrow/build-lock-token-tx/{escrow_id}")
    assert tok_tx_res.status_code == 200
    sub_tok = client.post(
        "/api/escrow/submit-signed-lock",
        json={"escrow_id": escrow_id, "signed_b64": tok_tx_res.get_json()["data"], "lock_type": "token"},
    )
    assert sub_tok.status_code == 200

    pay_tx_res = client.get(f"/api/escrow/build-lock-payment-tx/{escrow_id}")
    assert pay_tx_res.status_code == 200
    sub_pay = client.post(
        "/api/escrow/submit-signed-lock",
        json={"escrow_id": escrow_id, "signed_b64": pay_tx_res.get_json()["data"][0], "lock_type": "payment"},
    )
    assert sub_pay.status_code == 200
    assert sub_pay.get_json()["data"]["settled"] is True

    # 7. Upload UTR + seller approval -> completely_settled
    utr_res = client.post(
        "/api/escrow/upload-utr",
        json={"escrow_id": escrow_id, "utr_number": "UTR99887766", "caller_wallet": buyer},
    )
    assert utr_res.status_code == 200

    offchain = client.post(
        "/api/escrow/settle-offchain",
        json={"escrow_id": escrow_id, "caller_wallet": seller},
    )
    assert offchain.status_code == 200

    detail = client.get(f"/api/escrow/detail/{escrow_id}").get_json()["data"]
    assert detail["status"] == "completely_settled"

    # 8. Buyer now owns land in portfolio and can re-list it
    port = client.get(f"/api/portfolio/{buyer}").get_json()["data"]
    assert len(port) == 1
    assert port[0]["rtc_number"] == "RTC/KA/BLR/001"

    relist = client.post(
        "/api/relist-property",
        json={"property_type": "land", "rtc_number": "RTC/KA/BLR/001", "seller_wallet": buyer, "price": 4.0, "expiry_days": 5},
    )
    assert relist.status_code == 201
    assert relist.get_json()["data"]["price"] == 4.0


def test_flat_selective_minting_listing_ops_and_clawback(env, monkeypatch):
    client = env["client"]
    seller = env["seller"]
    buyer = env["buyer"]

    # 1. Verify RERA returns available flats [101, 102]
    v1 = client.post(
        "/api/verify",
        json={"property_type": "flat", "identifier": "PRM/KA/RERA/011", "seller_wallet": seller},
    )
    assert v1.status_code == 200
    assert v1.get_json()["data"]["available_flats"] == ["101", "102"]

    # 2. Mint only flat 101
    t1 = client.post(
        "/api/tokenise",
        json={
            "property_type": "flat",
            "identifier": "PRM/KA/RERA/011",
            "seller_wallet": seller,
            "price": 5.0,
            "flat_numbers": ["101"],
        },
    )
    assert t1.status_code == 201
    d1 = t1.get_json()["data"]
    assert d1["flat_numbers"] == ["101"]

    raw_tx = encoding.msgpack_decode(d1["unsigned_txns"][0])
    signed = encoding.msgpack_encode(raw_tx.sign(env["seller_sk"]))
    c1 = client.post(
        "/api/tokenise-complete",
        json={
            "property_type": "flat",
            "seller_wallet": seller,
            "signed_txns": [signed],
            "asset_ids": [d1["assets"][0]["asset_id"]],
            "rera_id": "PRM/KA/RERA/011",
            "flat_numbers": ["101"],
            "price": 5.0,
        },
    )
    assert c1.status_code == 200
    listing_id = c1.get_json()["data"]["listing_ids"][0]

    # Only 102 remains available; project not yet marked fully generated
    v2 = client.post(
        "/api/verify",
        json={"property_type": "flat", "identifier": "PRM/KA/RERA/011", "seller_wallet": seller},
    )
    assert v2.status_code == 200
    assert v2.get_json()["data"]["available_flats"] == ["102"]

    # 3. Unlist, update price, relist, and search
    assert client.post("/api/unlist-property", json={"property_id": listing_id, "seller_wallet": seller}).status_code == 200
    assert client.post("/api/update-listing-price", json={"property_id": listing_id, "seller_wallet": seller, "price": 6.5}).status_code == 200
    assert client.post("/api/list-property", json={"property_id": listing_id, "seller_wallet": seller}).status_code == 200

    listed = client.get("/api/listings?q=Ocean&type=flat").get_json()["data"]
    assert len(listed) == 1
    assert listed[0]["price"] == 6.5

    # 4. Pending escrow cancel flow
    req1 = client.post("/api/buy-request", json={"listing_id": listing_id, "buyer_wallet": buyer, "amount": 6.5}).get_json()["data"][0]["id"]
    esc1 = client.post("/api/accept-deal", json={"request_id": req1, "seller_wallet": seller}).get_json()["data"][0]["id"]
    assert client.post("/api/escrow/cancel", json={"escrow_id": esc1, "caller_wallet": buyer}).status_code == 200
    assert client.get(f"/api/listings/{listing_id}").get_json()["data"]["status"] == "listed"

    # 5. Settled escrow -> early clawback blocked -> forced/expired clawback succeeds
    req2 = client.post("/api/buy-request", json={"listing_id": listing_id, "buyer_wallet": buyer, "amount": 6.5}).get_json()["data"][0]["id"]
    esc2 = client.post("/api/accept-deal", json={"request_id": req2, "seller_wallet": seller}).get_json()["data"][0]["id"]

    tok_tx = client.get(f"/api/escrow/build-lock-token-tx/{esc2}").get_json()["data"]
    client.post("/api/escrow/submit-signed-lock", json={"escrow_id": esc2, "signed_b64": tok_tx, "lock_type": "token"})
    pay_tx = client.get(f"/api/escrow/build-lock-payment-tx/{esc2}").get_json()["data"][0]
    client.post("/api/escrow/submit-signed-lock", json={"escrow_id": esc2, "signed_b64": pay_tx, "lock_type": "payment"})

    early = client.post("/api/escrow/expire", json={"escrow_id": esc2, "caller_wallet": seller})
    assert early.status_code == 400

    monkeypatch.setenv("ALLOW_EARLY_CLAWBACK", "true")
    clawback = client.post("/api/escrow/expire", json={"escrow_id": esc2, "caller_wallet": seller})
    assert clawback.status_code == 200
    assert client.get(f"/api/listings/{listing_id}").get_json()["data"]["status"] == "listed"
    assert client.get(f"/api/escrow/detail/{esc2}").get_json()["data"]["status"] == "cancelled"

    hist = client.get(f"/api/property-history?listing_id={listing_id}")
    assert hist.status_code == 200
    assert len(hist.get_json()["data"]) >= 1


def test_upload_doc(env, monkeypatch):
    monkeypatch.setattr(
        api_main,
        "pin_file_to_ipfs",
        lambda _b, _fn, _ct: {"ipfs_hash": "QmFileCid", "ipfs_url": "https://gateway.pinata.cloud/ipfs/QmFileCid"},
    )
    import io

    res = env["client"].post(
        "/api/upload-doc",
        data={"file": (io.BytesIO(b"%PDF-1.4 test"), "deed.pdf")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 200
    assert res.get_json()["data"]["ipfs_hash"] == "QmFileCid"

