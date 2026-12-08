import base64
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from algosdk import encoding, transaction
from pyteal import And, Cond, Global, Gtxn, Int, Mode, Txn, TxnType, Addr, compileTeal

from rera_token_create import (
    CREATOR_ADDR,
    CREATOR_SK,
    _require_creator,
    _require_supabase,
    _wait_for_confirmation,
    algod_client,
    safe_db_update,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _get_escrow_token_id(escrow: Dict[str, Any]) -> int:
    val = escrow.get("token_id")
    if val is None:
        val = escrow.get("asset_id")
    if val is None:
        raise ValueError("Escrow record is missing token_id")
    return int(val)


def _is_asset_frozen(addr: str, asset_id: int) -> Optional[bool]:
    try:
        info = algod_client.account_asset_info(addr, int(asset_id))
        return bool(info.get("asset-holding", {}).get("is-frozen", False))
    except Exception:
        return None


def _ensure_unfrozen(target_addr: str, asset_id: int) -> None:
    """Unfreeze target_addr for asset_id only if currently frozen or unknown."""
    frozen = _is_asset_frozen(target_addr, asset_id)
    if frozen is False:
        return
    creator_sk, creator_addr = _require_creator()
    params = algod_client.suggested_params()
    unfreeze_txn = transaction.AssetFreezeTxn(
        sender=creator_addr,
        sp=params,
        index=int(asset_id),
        target=target_addr,
        new_freeze_state=False,
    )
    stxn = unfreeze_txn.sign(creator_sk)
    txid = algod_client.send_transaction(stxn)
    _wait_for_confirmation(txid)


def _attach_latest_history_txid(
    txid: str,
    new_owner_wallet: str,
    flat_id: Optional[str] = None,
    rtc_number: Optional[str] = None,
) -> None:
    """Attach on-chain txid to the most recent ownership history row created by DB trigger."""
    if not txid:
        return
    db = _require_supabase()
    try:
        q = (
            db.table("property_ownership_history")
            .select("id, transaction_signature")
            .eq("new_owner_wallet", new_owner_wallet)
            .order("transfer_date", desc=True)
            .limit(1)
        )
        if flat_id:
            q = q.eq("flat_id", flat_id)
        elif rtc_number:
            q = q.eq("rtc_number", rtc_number)
        res = q.execute()
        if res.data and not res.data[0].get("transaction_signature"):
            db.table("property_ownership_history").update(
                {"transaction_signature": txid}
            ).eq("id", res.data[0]["id"]).execute()
    except Exception as exc:
        print(f"[HISTORY] Warning updating transaction_signature: {exc}")


def escrow_program(buyer_addr: str, seller_addr: str, asset_id: int, amount: int):
    """
    Stateless Smart Contract restricting the Escrow Address to only 2 actions:
    1. Opting into the ASA (Group Size 1)
    2. Atomic Settlement (Group Size 3: ASA to Buyer, ALGO to Seller, Freeze Asset on Buyer)
    """
    _, creator_addr = _require_creator()

    is_opt_in = And(
        Global.group_size() == Int(1),
        Txn.type_enum() == TxnType.AssetTransfer,
        Txn.xfer_asset() == Int(asset_id),
        Txn.asset_receiver() == Txn.sender(),
        Txn.asset_amount() == Int(0),
        Txn.fee() <= Int(2000),
        Txn.rekey_to() == Global.zero_address(),
    )

    is_settle = And(
        Global.group_size() == Int(3),
        # Txn 0: ASA to Buyer
        Gtxn[0].type_enum() == TxnType.AssetTransfer,
        Gtxn[0].xfer_asset() == Int(asset_id),
        Gtxn[0].asset_receiver() == Addr(buyer_addr),
        Gtxn[0].asset_amount() == Int(1),
        Gtxn[0].sender() == Txn.sender(),
        Gtxn[0].fee() <= Int(2000),
        Gtxn[0].rekey_to() == Global.zero_address(),
        # Txn 1: Algo Payment to Seller
        Gtxn[1].type_enum() == TxnType.Payment,
        Gtxn[1].receiver() == Addr(seller_addr),
        Gtxn[1].amount() >= Int(amount),
        Gtxn[1].sender() == Txn.sender(),
        Gtxn[1].fee() <= Int(2000),
        Gtxn[1].rekey_to() == Global.zero_address(),
        # Txn 2: Freeze Asset for Buyer (Phase 3 Lock)
        Gtxn[2].type_enum() == TxnType.AssetFreeze,
        Gtxn[2].freeze_asset() == Int(asset_id),
        Gtxn[2].freeze_asset_account() == Addr(buyer_addr),
        Gtxn[2].freeze_asset_frozen() == Int(1),
        Gtxn[2].sender() == Addr(creator_addr),
        Gtxn[2].fee() <= Int(2000),
        Gtxn[2].rekey_to() == Global.zero_address(),
    )

    return Cond([is_opt_in, Int(1)], [is_settle, Int(1)])


def get_compiled_escrow(
    buyer_addr: str, seller_addr: str, asset_id: int, amount: int
) -> transaction.LogicSigAccount:
    program_ast = escrow_program(buyer_addr, seller_addr, asset_id, amount)
    teal_src = compileTeal(program_ast, mode=Mode.Signature, version=5)
    compilation_result = algod_client.compile(teal_src)
    program_bytes = base64.b64decode(compilation_result["result"])
    return transaction.LogicSigAccount(program_bytes)


def fund_and_optin_lsig(lsig: transaction.LogicSigAccount, asset_id: int) -> None:
    """
    Called upon contract deployment.
    Funds minimum balance and opts-in to the ASA so the Escrow can receive it.
    """
    creator_sk, creator_addr = _require_creator()
    escrow_addr = lsig.address()
    params = algod_client.suggested_params()

    fund_txn = transaction.PaymentTxn(
        sender=creator_addr,
        sp=params,
        receiver=escrow_addr,
        amt=205000,
    )
    stxn_fund = fund_txn.sign(creator_sk)
    txid_fund = algod_client.send_transaction(stxn_fund)
    _wait_for_confirmation(txid_fund)

    params = algod_client.suggested_params()
    optin_txn = transaction.AssetTransferTxn(
        sender=escrow_addr,
        sp=params,
        receiver=escrow_addr,
        amt=0,
        index=int(asset_id),
    )
    stxn_optin = transaction.LogicSigTransaction(optin_txn, lsig)
    txid_optin = algod_client.send_transaction(stxn_optin)
    _wait_for_confirmation(txid_optin)

    _ensure_unfrozen(escrow_addr, int(asset_id))


def create_escrow_contract(
    buyer_addr: str, seller_addr: str, asset_id: int, amount_algo: float
) -> Dict[str, str]:
    """Generate and fund the TEAL LogicSig escrow contract."""
    amount_microalgos = int(round(amount_algo * 1_000_000))
    lsig = get_compiled_escrow(buyer_addr, seller_addr, int(asset_id), amount_microalgos)
    fund_and_optin_lsig(lsig, int(asset_id))
    encoded_bytes = base64.b64encode(lsig.lsig.logic).decode("utf-8")
    return {
        "address": lsig.address(),
        "compiled_teal": encoded_bytes,
    }


def get_escrow_details(escrow_id: str) -> Dict[str, Any]:
    """Fetch an escrow row from the database."""
    db = _require_supabase()
    res = db.table("escrows").select("*").eq("id", escrow_id).single().execute()
    if not res.data:
        raise ValueError(f"Escrow {escrow_id} not found")
    return res.data


def update_escrow_status(escrow_id: str, updates: Dict[str, Any]) -> None:
    """Update escrow columns safely."""
    safe_db_update("escrows", "id", escrow_id, updates)


def simulate_lock_token(escrow_id: str) -> None:
    """For backend testing: transfers ASA from creator to escrow address."""
    creator_sk, creator_addr = _require_creator()
    escrow = get_escrow_details(escrow_id)
    asset_id = _get_escrow_token_id(escrow)
    escrow_addr = escrow["escrow_address"]

    params = algod_client.suggested_params()
    try:
        xfer_txn = transaction.AssetTransferTxn(
            sender=creator_addr,
            sp=params,
            receiver=escrow_addr,
            amt=1,
            index=asset_id,
        )
        stxn = xfer_txn.sign(creator_sk)
        txid = algod_client.send_transaction(stxn)
        _wait_for_confirmation(txid)
    except Exception as exc:
        print(f"Simulation mock warning (creator lacks asset): {exc}")

    update_escrow_status(
        escrow_id,
        {
            "token_locked": True,
            "status": "token_locked",
            "updated_at": _utc_now().isoformat(),
        },
    )
    check_settlement(escrow_id)


def simulate_lock_payment(escrow_id: str) -> None:
    """For backend testing: transfers ALGO from creator to escrow address."""
    creator_sk, creator_addr = _require_creator()
    escrow = get_escrow_details(escrow_id)
    amount_microalgos = int(round(float(escrow["amount"]) * 1_000_000))
    escrow_addr = escrow["escrow_address"]

    params = algod_client.suggested_params()
    xfer_txn = transaction.PaymentTxn(
        sender=creator_addr,
        sp=params,
        receiver=escrow_addr,
        amt=amount_microalgos,
    )
    try:
        stxn = xfer_txn.sign(creator_sk)
        txid = algod_client.send_transaction(stxn)
        _wait_for_confirmation(txid)
    except Exception as exc:
        print(f"Simulation mock warning (capital failure): {exc}")

    update_escrow_status(
        escrow_id,
        {
            "payment_locked": True,
            "status": "payment_locked",
            "updated_at": _utc_now().isoformat(),
        },
    )
    check_settlement(escrow_id)


def build_lock_token_txn_b64(escrow_id: str) -> str:
    """
    Build unsigned AssetTransferTxn for the seller to send ASA to escrow.
    Returns Base64-encoded msgpack bytes ready for Pera Wallet signing.
    """
    escrow = get_escrow_details(escrow_id)
    if escrow.get("status") in ("settled", "completely_settled", "cancelled"):
        raise ValueError(f"Escrow is already {escrow.get('status')}.")
    if escrow.get("token_locked"):
        raise ValueError("Property token is already locked in escrow.")

    asset_id = _get_escrow_token_id(escrow)
    escrow_addr = escrow["escrow_address"]
    seller_addr = escrow["seller_wallet"]

    _ensure_unfrozen(seller_addr, asset_id)
    _ensure_unfrozen(escrow_addr, asset_id)

    params = algod_client.suggested_params()
    xfer_txn = transaction.AssetTransferTxn(
        sender=seller_addr,
        sp=params,
        receiver=escrow_addr,
        amt=1,
        index=asset_id,
    )
    return encoding.msgpack_encode(xfer_txn)


def check_if_opted_in(addr: str, asset_id: int) -> bool:
    try:
        algod_client.account_asset_info(addr, int(asset_id))
        return True
    except Exception:
        return False


def build_lock_payment_txn_b64(escrow_id: str) -> list[str]:
    """
    Build unsigned transactions: optional ASA Opt-In + ALGO Payment.
    Returns list of Base64-encoded msgpack bytes for Pera Wallet.
    """
    escrow = get_escrow_details(escrow_id)
    if escrow.get("status") in ("settled", "completely_settled", "cancelled"):
        raise ValueError(f"Escrow is already {escrow.get('status')}.")
    if escrow.get("payment_locked"):
        raise ValueError("Escrow payment is already locked.")

    amount_microalgos = int(round(float(escrow["amount"]) * 1_000_000))
    escrow_addr = escrow["escrow_address"]
    buyer_addr = escrow["buyer_wallet"]
    asset_id = _get_escrow_token_id(escrow)

    params = algod_client.suggested_params()
    txn_pay = transaction.PaymentTxn(
        sender=buyer_addr,
        sp=params,
        receiver=escrow_addr,
        amt=amount_microalgos,
    )

    if not check_if_opted_in(buyer_addr, asset_id):
        txn_opt = transaction.AssetTransferTxn(
            sender=buyer_addr,
            sp=params,
            receiver=buyer_addr,
            amt=0,
            index=asset_id,
        )
        gid = transaction.calculate_group_id([txn_opt, txn_pay])
        txn_opt.group = gid
        txn_pay.group = gid
        return [encoding.msgpack_encode(txn_opt), encoding.msgpack_encode(txn_pay)]

    return [encoding.msgpack_encode(txn_pay)]


def submit_signed_lock(escrow_id: str, signed_b64: Any, lock_type: str) -> Dict[str, Any]:
    """Submit a Pera-signed msgpack transaction (or group), update DB, and check settlement."""
    if lock_type not in ("token", "payment"):
        raise ValueError("lock_type must be 'token' or 'payment'")

    escrow = get_escrow_details(escrow_id)
    if escrow.get("status") in ("settled", "completely_settled", "cancelled"):
        raise ValueError(f"Escrow is already {escrow.get('status')}.")

    if isinstance(signed_b64, list):
        raw_bytes = b"".join(base64.b64decode(item) for item in signed_b64)
        payload_b64 = base64.b64encode(raw_bytes).decode("utf-8")
    else:
        payload_b64 = signed_b64

    txid = algod_client.send_raw_transaction(payload_b64)
    _wait_for_confirmation(txid)

    now_iso = _utc_now().isoformat()
    if lock_type == "token":
        updates = {
            "token_locked": True,
            "status": "token_locked",
            "lock_token_txid": txid,
            "updated_at": now_iso,
        }
    else:
        updates = {
            "payment_locked": True,
            "status": "payment_locked",
            "lock_payment_txid": txid,
            "updated_at": now_iso,
        }

    update_escrow_status(escrow_id, updates)
    settle_txid = check_settlement(escrow_id)
    return {
        "txid": txid,
        "settled": bool(settle_txid),
        "settle_txid": settle_txid,
    }


def check_settlement(escrow_id: str) -> Optional[str]:
    """If both token & payment are locked, execute the atomic swap."""
    escrow = get_escrow_details(escrow_id)
    if (
        escrow.get("token_locked")
        and escrow.get("payment_locked")
        and escrow.get("status") not in ("settled", "completely_settled", "cancelled")
    ):
        return execute_atomic_swap(escrow)
    return None


def execute_atomic_swap(escrow: Dict[str, Any]) -> str:
    """
    Execute the PyTeal LogicSig atomic swap:
      Txn 0: ASA -> Buyer
      Txn 1: ALGO -> Seller
      Txn 2: Freeze ASA on Buyer (Phase 3 off-chain fiat protection)
    """
    db = _require_supabase()
    creator_sk, creator_addr = _require_creator()

    buyer_wallet = escrow["buyer_wallet"]
    seller_wallet = escrow["seller_wallet"]
    asset_id = _get_escrow_token_id(escrow)
    amount_microalgos = int(round(float(escrow["amount"]) * 1_000_000))

    lsig = get_compiled_escrow(buyer_wallet, seller_wallet, asset_id, amount_microalgos)
    escrow_addr = lsig.address()

    _ensure_unfrozen(buyer_wallet, asset_id)
    params = algod_client.suggested_params()

    tx0 = transaction.AssetTransferTxn(
        sender=escrow_addr,
        sp=params,
        receiver=buyer_wallet,
        amt=1,
        index=asset_id,
    )
    tx1 = transaction.PaymentTxn(
        sender=escrow_addr,
        sp=params,
        receiver=seller_wallet,
        amt=amount_microalgos,
    )
    tx2 = transaction.AssetFreezeTxn(
        sender=creator_addr,
        sp=params,
        index=asset_id,
        target=buyer_wallet,
        new_freeze_state=True,
    )

    gid = transaction.calculate_group_id([tx0, tx1, tx2])
    tx0.group = gid
    tx1.group = gid
    tx2.group = gid

    stx0 = transaction.LogicSigTransaction(tx0, lsig)
    stx1 = transaction.LogicSigTransaction(tx1, lsig)
    stx2 = tx2.sign(creator_sk)

    txid = algod_client.send_transactions([stx0, stx1, stx2])
    _wait_for_confirmation(txid)

    override_sec = os.environ.get("ESCROW_EXPIRY_SECONDS", "").strip()
    if override_sec.isdigit() and int(override_sec) > 0:
        expires_at = (_utc_now() + timedelta(seconds=int(override_sec))).isoformat()
    else:
        expiry_days = max(1, int(escrow.get("expiry_days") or 7))
        expires_at = (_utc_now() + timedelta(days=expiry_days)).isoformat()

    now_iso = _utc_now().isoformat()
    update_escrow_status(
        escrow["id"],
        {
            "status": "settled",
            "settle_txid": txid,
            "expires_at": expires_at,
            "updated_at": now_iso,
        },
    )

    db.table("buy_requests").update({"status": "settled", "updated_at": now_iso}).eq(
        "id", escrow["buy_request_id"]
    ).execute()

    req = (
        db.table("buy_requests")
        .select("listing_id")
        .eq("id", escrow["buy_request_id"])
        .single()
        .execute()
    )
    if req.data:
        listing_id = req.data["listing_id"]
        db.table("property_listings").update({"status": "sold", "updated_at": now_iso}).eq(
            "id", listing_id
        ).execute()

        listing = (
            db.table("property_listings")
            .select("*")
            .eq("id", listing_id)
            .single()
            .execute()
            .data
        )
        buyer = (
            db.table("users")
            .select("*")
            .eq("wallet_address", buyer_wallet)
            .single()
            .execute()
            .data
        )
        if listing and buyer:
            if listing.get("flat_id"):
                db.table("apartment_records").update(
                    {
                        "flat_owner_wallet": buyer_wallet,
                        "flat_owner_pan": buyer["pan_number"],
                        "flat_owner_name": buyer["full_name"],
                        "updated_at": now_iso,
                    }
                ).eq("flat_id", listing["flat_id"]).execute()
                _attach_latest_history_txid(
                    txid, buyer_wallet, flat_id=listing["flat_id"]
                )
            elif listing.get("rtc_number"):
                db.table("rtc_records").update(
                    {
                        "owner_wallet": buyer_wallet,
                        "owner_pan": buyer["pan_number"],
                        "owner_name": buyer["full_name"],
                        "updated_at": now_iso,
                    }
                ).eq("rtc_number", listing["rtc_number"]).execute()
                _attach_latest_history_txid(
                    txid, buyer_wallet, rtc_number=listing["rtc_number"]
                )

    return txid


def settle_offchain(escrow_id: str, caller_wallet: Optional[str] = None) -> str:
    """
    Phase 3 completion: seller approves buyer's off-chain UTR payment.
    Unfreezes the ASA in the buyer's wallet.
    """
    creator_sk, creator_addr = _require_creator()
    escrow = get_escrow_details(escrow_id)

    if caller_wallet and caller_wallet != escrow["seller_wallet"]:
        raise PermissionError("Only the seller can approve UTR payment and release the token.")
    if escrow.get("status") != "settled":
        raise ValueError(f"Escrow must be in 'settled' status to approve UTR (current: {escrow.get('status')}).")
    if not escrow.get("utr_number"):
        raise ValueError("Buyer has not uploaded a UTR reference yet.")

    buyer_wallet = escrow["buyer_wallet"]
    asset_id = _get_escrow_token_id(escrow)

    params = algod_client.suggested_params()
    unfreeze_txn = transaction.AssetFreezeTxn(
        sender=creator_addr,
        sp=params,
        index=asset_id,
        target=buyer_wallet,
        new_freeze_state=False,
    )
    stxn = unfreeze_txn.sign(creator_sk)
    txid = algod_client.send_transaction(stxn)
    _wait_for_confirmation(txid)

    update_escrow_status(
        escrow_id,
        {
            "status": "completely_settled",
            "offchain_txid": txid,
            "updated_at": _utc_now().isoformat(),
        },
    )
    return txid


def expire_escrow(escrow_id: str, caller_wallet: Optional[str] = None) -> str:
    """
    Seller reclaims the frozen property token via Algorand Clawback if buyer defaults
    on off-chain fiat payment past expiry.
    """
    db = _require_supabase()
    creator_sk, creator_addr = _require_creator()
    escrow = get_escrow_details(escrow_id)

    if caller_wallet and caller_wallet != escrow["seller_wallet"]:
        raise PermissionError("Only the seller can invoke clawback on this escrow.")
    if escrow.get("status") != "settled":
        raise ValueError(f"Clawback only applies to settled escrows awaiting fiat settlement (current: {escrow.get('status')}).")

    allow_early = os.environ.get("ALLOW_EARLY_CLAWBACK", "false").lower() == "true"
    if not allow_early and escrow.get("expires_at"):
        exp_dt = datetime.fromisoformat(str(escrow["expires_at"]).replace("Z", "+00:00"))
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        if _utc_now() <= exp_dt:
            raise ValueError("Escrow has not expired yet. Clawback is allowed only after expiry.")

    buyer_wallet = escrow["buyer_wallet"]
    seller_wallet = escrow["seller_wallet"]
    asset_id = _get_escrow_token_id(escrow)

    params = algod_client.suggested_params()
    clawback_txn = transaction.AssetTransferTxn(
        sender=creator_addr,
        sp=params,
        receiver=seller_wallet,
        amt=1,
        index=asset_id,
        revocation_target=buyer_wallet,
    )
    unfreeze_txn = transaction.AssetFreezeTxn(
        sender=creator_addr,
        sp=params,
        index=asset_id,
        target=seller_wallet,
        new_freeze_state=False,
    )

    gid = transaction.calculate_group_id([clawback_txn, unfreeze_txn])
    clawback_txn.group = gid
    unfreeze_txn.group = gid

    stxn1 = clawback_txn.sign(creator_sk)
    stxn2 = unfreeze_txn.sign(creator_sk)

    txid = algod_client.send_transactions([stxn1, stxn2])
    _wait_for_confirmation(txid)

    now_iso = _utc_now().isoformat()
    update_escrow_status(escrow_id, {"status": "cancelled", "updated_at": now_iso})

    req = (
        db.table("buy_requests")
        .select("listing_id")
        .eq("id", escrow["buy_request_id"])
        .single()
        .execute()
    )
    if req.data:
        listing_id = req.data["listing_id"]
        db.table("property_listings").update({"status": "listed", "updated_at": now_iso}).eq(
            "id", listing_id
        ).execute()

        listing = (
            db.table("property_listings")
            .select("*")
            .eq("id", listing_id)
            .single()
            .execute()
            .data
        )
        seller = (
            db.table("users")
            .select("*")
            .eq("wallet_address", seller_wallet)
            .single()
            .execute()
            .data
        )
        if listing and seller:
            if listing.get("flat_id"):
                db.table("apartment_records").update(
                    {
                        "flat_owner_wallet": seller_wallet,
                        "flat_owner_pan": seller["pan_number"],
                        "flat_owner_name": seller["full_name"],
                        "updated_at": now_iso,
                    }
                ).eq("flat_id", listing["flat_id"]).execute()
                _attach_latest_history_txid(
                    txid, seller_wallet, flat_id=listing["flat_id"]
                )
            elif listing.get("rtc_number"):
                db.table("rtc_records").update(
                    {
                        "owner_wallet": seller_wallet,
                        "owner_pan": seller["pan_number"],
                        "owner_name": seller["full_name"],
                        "updated_at": now_iso,
                    }
                ).eq("rtc_number", listing["rtc_number"]).execute()
                _attach_latest_history_txid(
                    txid, seller_wallet, rtc_number=listing["rtc_number"]
                )

    db.table("buy_requests").update({"status": "cancelled", "updated_at": now_iso}).eq(
        "id", escrow["buy_request_id"]
    ).execute()
    return txid


def cancel_pending_escrow(escrow_id: str, caller_wallet: Optional[str] = None) -> None:
    """Cancel an escrow only before either party has locked tokens or ALGO."""
    db = _require_supabase()
    escrow = get_escrow_details(escrow_id)

    if caller_wallet and caller_wallet not in (escrow["seller_wallet"], escrow["buyer_wallet"]):
        raise PermissionError("Only the buyer or seller can cancel this escrow.")
    if escrow.get("token_locked") or escrow.get("payment_locked") or escrow.get("status") != "pending":
        raise ValueError("Cannot cancel escrow after token or payment has been locked.")

    now_iso = _utc_now().isoformat()
    update_escrow_status(escrow_id, {"status": "cancelled", "updated_at": now_iso})
    db.table("buy_requests").update({"status": "cancelled", "updated_at": now_iso}).eq(
        "id", escrow["buy_request_id"]
    ).execute()
    if escrow.get("property_id"):
        db.table("property_listings").update({"status": "listed", "updated_at": now_iso}).eq(
            "id", escrow["property_id"]
        ).execute()
