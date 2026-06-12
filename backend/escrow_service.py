import base64
from typing import Dict, Any
from datetime import datetime

from pyteal import *
from algosdk import account, mnemonic, transaction, logic, encoding
from rera_token_create import supabase, algod_client, CREATOR_MNEMONIC, CREATOR_SK, CREATOR_ADDR, _wait_for_confirmation

def escrow_program(buyer_addr: str, seller_addr: str, asset_id: int, amount: int):
    """
    Stateless Smart Contract restricting the Escrow Address to only 2 actions:
    1. Opting into the ASA (Group Size 1)
    2. Atomic Settlement (Group Size 2: ASA to Buyer, ALGO to Seller)
    """
    # 1. ASA Opt-In Condition
    is_opt_in = And(
        Global.group_size() == Int(1),
        Txn.type_enum() == TxnType.AssetTransfer,
        Txn.xfer_asset() == Int(asset_id),
        Txn.asset_receiver() == Txn.sender(),
        Txn.asset_amount() == Int(0),
        Txn.fee() <= Int(2000),
        Txn.rekey_to() == Global.zero_address()
    )
    
    # 2. Atomic Settle Condition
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
        Gtxn[2].sender() == Addr(CREATOR_ADDR),
        Gtxn[2].fee() <= Int(2000),
        Gtxn[2].rekey_to() == Global.zero_address()
    )
    
    program = Cond(
        [is_opt_in, Int(1)],
        [is_settle, Int(1)]
    )
    
    return program

def get_compiled_escrow(buyer_addr: str, seller_addr: str, asset_id: int, amount: int) -> transaction.LogicSigAccount:
    program_ast = escrow_program(buyer_addr, seller_addr, asset_id, amount)
    teal_src = compileTeal(program_ast, mode=Mode.Signature, version=5)
    
    compilation_result = algod_client.compile(teal_src)
    program_bytes = base64.b64decode(compilation_result['result'])
    return transaction.LogicSigAccount(program_bytes)

def fund_and_optin_lsig(lsig: transaction.LogicSigAccount, asset_id: int):
    """
    Called intimately upon contract deployment.
    Forces minimum balance and opts-in to the ASA so the Escrow can receive it. 
    """
    escrow_addr = lsig.address()
    params = algod_client.suggested_params()
    
    # 1. Fund from Creator 
    fund_txn = transaction.PaymentTxn(
        sender=CREATOR_ADDR,
        sp=params,
        receiver=escrow_addr,
        amt=205000
    )
    stxn_fund = fund_txn.sign(CREATOR_SK)
    txid_fund = algod_client.send_transaction(stxn_fund)
    _wait_for_confirmation(txid_fund)
    
    # 2. ASA Opt-In signed by LogicSig itself
    params = algod_client.suggested_params()
    optin_txn = transaction.AssetTransferTxn(
        sender=escrow_addr,
        sp=params,
        receiver=escrow_addr,
        amt=0,
        index=asset_id
    )
    stxn_optin = transaction.LogicSigTransaction(optin_txn, lsig)
    txid_optin = algod_client.send_transaction(stxn_optin)
    _wait_for_confirmation(txid_optin)

    # 3. Ensure Escrow Address is unfrozen (default-frozen ASAs are frozen after opt-in)
    params = algod_client.suggested_params()
    unfreeze_escrow = transaction.AssetFreezeTxn(
        sender=CREATOR_ADDR,
        sp=params,
        index=asset_id,
        target=escrow_addr,
        new_freeze_state=False
    )
    stxn_unfreeze = unfreeze_escrow.sign(CREATOR_SK)
    txid_unfreeze = algod_client.send_transaction(stxn_unfreeze)
    _wait_for_confirmation(txid_unfreeze)
    print(f"Escrow address {escrow_addr} unfrozen successfully")

def create_escrow_contract(buyer_addr: str, seller_addr: str, asset_id: int, amount_algo: float) -> Dict[str, str]:
    """Generates the TEAL contract and returns its metadata"""
    amount_microalgos = int(amount_algo * 1_000_000)
    lsig = get_compiled_escrow(buyer_addr, seller_addr, asset_id, amount_microalgos)
    
    # Prep it for the blockchain
    fund_and_optin_lsig(lsig, asset_id)
    
    encoded_bytes = base64.b64encode(lsig.lsig.logic).decode('utf-8')
    
    return {
        "address": lsig.address(),
        "compiled_teal": encoded_bytes
    }

def get_escrow_details(escrow_id: str) -> Dict[str, Any]:
    """Fetch an escrow from the database."""
    res = supabase.table("escrows").select("*").eq("id", escrow_id).single().execute()
    if not res.data:
        raise ValueError(f"Escrow {escrow_id} not found")
    
    return res.data

def update_escrow_status(escrow_id: str, updates: Dict[str, Any]):
    """Update escrow columns."""
    supabase.table("escrows").update(updates).eq("id", escrow_id).execute()

def simulate_lock_token(escrow_id: str):
    """
    For backend testing: mints an identical ASA or transfers directly from creator
    to the Escrow address to satisfy Smart Contract holding requirements.
    """
    escrow = get_escrow_details(escrow_id)
    asset_id = int(escrow["token_id"])
    escrow_addr = escrow["escrow_address"]
    
    params = algod_client.suggested_params()
    
    # In a fully integrated workflow, seller signs this. Here we force it from creator for test.
    # Note: If creator holds it! 
    # If not, execution will fail, but since creator minted the testing ASAs, it usually works.
    try:
        xfer_txn = transaction.AssetTransferTxn(
            sender=CREATOR_ADDR,
            sp=params,
            receiver=escrow_addr,
            amt=1,
            index=asset_id
        )
        stxn = xfer_txn.sign(CREATOR_SK)
        txid = algod_client.send_transaction(stxn)
        _wait_for_confirmation(txid)
    except Exception as e:
        print(f"Simulation force mock warning (creator lacks asset): {e}")
        
    update_escrow_status(escrow_id, {"token_locked": True, "status": "token_locked"})
    check_settlement(escrow_id)

def simulate_lock_payment(escrow_id: str):
    """
    For backend testing: transfers ALGO from creator to Escrow address
    to satisfy Smart Contract capital requirements.
    """
    escrow = get_escrow_details(escrow_id)
    amount_microalgos = int(float(escrow["amount"]) * 1_000_000)
    escrow_addr = escrow["escrow_address"]
    
    params = algod_client.suggested_params()
    xfer_txn = transaction.PaymentTxn(
        sender=CREATOR_ADDR,
        sp=params,
        receiver=escrow_addr,
        amt=amount_microalgos
    )
    try:
        stxn = xfer_txn.sign(CREATOR_SK)
        txid = algod_client.send_transaction(stxn)
        _wait_for_confirmation(txid)
    except Exception as e:
        print(f"Simulation force mock warning (capital failure): {e}")
    
    update_escrow_status(escrow_id, {"payment_locked": True, "status": "payment_locked"})
    check_settlement(escrow_id)

def build_lock_token_txn_b64(escrow_id: str) -> str:
    """
    Builds an unsigned AssetTransferTxn for the SELLER to send the ASA
    to the escrow address.
    Returns Base64-encoded msgpack bytes ready for Pera Wallet signing.
    """
    escrow = get_escrow_details(escrow_id)
    asset_id = int(escrow["token_id"])
    escrow_addr = escrow["escrow_address"]
    seller_addr = escrow["seller_wallet"]
    
    params = algod_client.suggested_params()
    
    # Unfreeze seller (sender) so they can transfer
    unfreeze_seller = transaction.AssetFreezeTxn(
        sender=CREATOR_ADDR,
        sp=params,
        index=asset_id,
        target=seller_addr,
        new_freeze_state=False
    )
    stxn_unfreeze = unfreeze_seller.sign(CREATOR_SK)
    txid_unfreeze = algod_client.send_transaction(stxn_unfreeze)
    _wait_for_confirmation(txid_unfreeze)
    print(f"Seller {seller_addr} unfrozen successfully")
    
    # Unfreeze escrow (recipient) so it can receive the token
    params = algod_client.suggested_params()
    unfreeze_escrow = transaction.AssetFreezeTxn(
        sender=CREATOR_ADDR,
        sp=params,
        index=asset_id,
        target=escrow_addr,
        new_freeze_state=False
    )
    stxn_unfreeze2 = unfreeze_escrow.sign(CREATOR_SK)
    txid_unfreeze2 = algod_client.send_transaction(stxn_unfreeze2)
    _wait_for_confirmation(txid_unfreeze2)
    print(f"Escrow {escrow_addr} unfrozen successfully")
    
    # Fresh params after unfreeze transactions
    params = algod_client.suggested_params()
    
    # Transfer ASA from SELLER → Escrow
    xfer_txn = transaction.AssetTransferTxn(
        sender=seller_addr,
        sp=params,
        receiver=escrow_addr,
        amt=1,
        index=asset_id
    )
    
    # msgpack_encode returns a base64 string of raw msgpack bytes
    return encoding.msgpack_encode(xfer_txn)

def check_if_opted_in(addr: str, asset_id: int) -> bool:
    try:
        algod_client.account_asset_info(addr, asset_id)
        return True
    except Exception as e:
        return False

def build_lock_payment_txn_b64(escrow_id: str) -> list:
    """
    Builds grouped unsigned transactions: ASA Opt-In + ALGO Payment
    Returns list of Base64-encoded msgpack bytes for Pera Wallet.
    """
    escrow = get_escrow_details(escrow_id)
    amount_microalgos = int(float(escrow["amount"]) * 1_000_000)
    escrow_addr = escrow["escrow_address"]
    buyer_addr = escrow["buyer_wallet"]
    asset_id = int(escrow["asset_id"])
    
    params = algod_client.suggested_params()
    
    # PAYMENT Transaction
    txn_pay = transaction.PaymentTxn(
        sender=buyer_addr,
        sp=params,
        receiver=escrow_addr,
        amt=amount_microalgos
    )
    
    needs_opt_in = not check_if_opted_in(buyer_addr, asset_id)

    if needs_opt_in:
        # OPT-IN Transaction
        txn_opt = transaction.AssetTransferTxn(
            sender=buyer_addr,
            sp=params,
            receiver=buyer_addr, # Self receive for opt-in
            amt=0,
            index=asset_id
        )
        
        gid = transaction.calculate_group_id([txn_opt, txn_pay])
        txn_opt.group = gid
        txn_pay.group = gid
        
        return [
            encoding.msgpack_encode(txn_opt),
            encoding.msgpack_encode(txn_pay)
        ]
    else:
        return [
            encoding.msgpack_encode(txn_pay)
        ]

def submit_signed_lock(escrow_id: str, signed_b64: str, lock_type: str):
    """Takes a Pera-signed msgpack transaction, submits it, and triggers settlement."""
    print("DEBUG submit_signed_lock -> len:", len(str(signed_b64)))
    
    # Actually submit to the network (expects Base64!)
    txid = algod_client.send_raw_transaction(signed_b64)
    _wait_for_confirmation(txid)
    
    # Update DB based on token vs payment
    if lock_type == "token":
        update_escrow_status(escrow_id, {"token_locked": True, "status": "token_locked"})
    elif lock_type == "payment":
        update_escrow_status(escrow_id, {"payment_locked": True, "status": "payment_locked"})
        
    check_settlement(escrow_id)

def check_settlement(escrow_id: str):
    """If both locked, execute atomic swap via deployed Smart Contract!"""
    escrow = get_escrow_details(escrow_id)
    if escrow["token_locked"] and escrow["payment_locked"] and escrow["status"] != "settled":
        execute_atomic_swap(escrow)

def execute_atomic_swap(escrow: Dict[str, Any]):
    """
    Executes the stateless smart contract group constraint!
    This will mathematically fail if conditions defined in PyTeal are violated.
    """
    buyer_wallet = escrow["buyer_wallet"]
    seller_wallet = escrow["seller_wallet"]
    asset_id = int(escrow["asset_id"])
    amount_microalgos = int(float(escrow["amount"]) * 1_000_000)
    
    lsig = get_compiled_escrow(buyer_wallet, seller_wallet, asset_id, amount_microalgos)
    escrow_addr = lsig.address()
    
    params = algod_client.suggested_params()
    
    # Ensure buyer is unfrozen so they can receive the token in the atomic swap
    try:
        unfreeze_buyer = transaction.AssetFreezeTxn(
            sender=CREATOR_ADDR,
            sp=params,
            index=asset_id,
            target=buyer_wallet,
            new_freeze_state=False
        )
        stxn_unfreeze = unfreeze_buyer.sign(CREATOR_SK)
        txid_unfreeze = algod_client.send_transaction(stxn_unfreeze)
        _wait_for_confirmation(txid_unfreeze)
    except Exception as e:
        print(f"Pre-swap buyer unfreeze warning: {e}")
    
    # Txn 0: ASA to Buyer
    tx0 = transaction.AssetTransferTxn(
        sender=escrow_addr,
        sp=params,
        receiver=buyer_wallet,
        amt=1,
        index=asset_id
    )
    
    # Txn 1: ALGO to Seller
    tx1 = transaction.PaymentTxn(
        sender=escrow_addr,
        sp=params,
        receiver=seller_wallet,
        amt=amount_microalgos
    )
    
    # Txn 2: Freeze Asset (Phase 3 Buyer Lock)
    tx2 = transaction.AssetFreezeTxn(
        sender=CREATOR_ADDR,
        sp=params,
        index=asset_id,
        target=buyer_wallet,
        new_freeze_state=True
    )
    
    # Group them together!
    gid = transaction.calculate_group_id([tx0, tx1, tx2])
    tx0.group = gid
    tx1.group = gid
    tx2.group = gid
    
    # LogicSig signs tx0 and tx1, Creator signs tx2
    stx0 = transaction.LogicSigTransaction(tx0, lsig)
    stx1 = transaction.LogicSigTransaction(tx1, lsig)
    stx2 = tx2.sign(CREATOR_SK)
    
    # Fire off to Algorand network
    txid = algod_client.send_transactions([stx0, stx1, stx2])
    _wait_for_confirmation(txid)
    
    # Update DB statuses upon successful validation by node
    from datetime import timedelta
    # expiry_days = int(escrow.get("expiry_days", 7))
    # TESTING ONLY: Setting expiry to 2 seconds so we can test the clawback
    expires_at = (datetime.utcnow() + timedelta(seconds=2)).isoformat()
    
    update_escrow_status(escrow["id"], {
        "status": "settled",
        "expires_at": expires_at,
        "updated_at": datetime.utcnow().isoformat()
    })
    
    supabase.table("buy_requests").update({"status": "settled"}).eq("id", escrow["buy_request_id"]).execute()
    
    req = supabase.table("buy_requests").select("listing_id").eq("id", escrow["buy_request_id"]).single().execute()
    if req.data:
        listing_id = req.data["listing_id"]
        supabase.table("property_listings").update({"status": "sold"}).eq("id", listing_id).execute()
        
        # Update Ownership to Buyer
        listing = supabase.table("property_listings").select("*").eq("id", listing_id).single().execute().data
        buyer = supabase.table("users").select("*").eq("wallet_address", buyer_wallet).single().execute().data
        if listing and buyer:
            if listing.get("flat_id"):
                supabase.table("apartment_records").update({
                    "flat_owner_wallet": buyer_wallet,
                    "flat_owner_pan": buyer["pan_number"],
                    "flat_owner_name": buyer["full_name"]
                }).eq("flat_id", listing["flat_id"]).execute()
            elif listing.get("rtc_number"):
                supabase.table("rtc_records").update({
                    "owner_wallet": buyer_wallet,
                    "owner_pan": buyer["pan_number"],
                    "owner_name": buyer["full_name"]
                }).eq("rtc_number", listing["rtc_number"]).execute()

def settle_offchain(escrow_id: str):
    """
    Called manually in Phase 3 (Step 9) after the buyer transfers
    fiat/offchain money to the seller, and the seller approves.
    Unfreezes the ASA in the buyer's wallet, granting them full transfer rights.
    """
    escrow = get_escrow_details(escrow_id)
    buyer_wallet = escrow["buyer_wallet"]
    asset_id = int(escrow["asset_id"])
    
    params = algod_client.suggested_params()
    
    # Unfreeze the asset
    unfreeze_txn = transaction.AssetFreezeTxn(
        sender=CREATOR_ADDR,
        sp=params,
        index=asset_id,
        target=buyer_wallet,
        new_freeze_state=False
    )
    
    stxn = unfreeze_txn.sign(CREATOR_SK)
    txid = algod_client.send_transaction(stxn)
    _wait_for_confirmation(txid)
    
    # Mark as completely settled
    update_escrow_status(escrow_id, {
        "status": "completely_settled",
        "updated_at": datetime.utcnow().isoformat() # Optional audit
    })

def expire_escrow(escrow_id: str):
    """
    Called manually by the seller when the buyer defaults on Phase 3 execution.
    Utilizes Algorand's Clawback mechanics to forcefully withdraw the Token 
    from the frozen buyer's wallet back to the seller, subsequently unfreezing it.
    """
    escrow = get_escrow_details(escrow_id)
    
    # Enforce Expiry Check on Backend (COMMENTED OUT FOR DEMO)
    # from datetime import datetime
    # if "expires_at" in escrow and escrow["expires_at"]:
    #     expires_at = datetime.fromisoformat(escrow["expires_at"])
    #     if datetime.utcnow() <= expires_at:
    #         raise ValueError("Escrow has not expired yet. Clawback is only allowed after expiry.")

    buyer_wallet = escrow["buyer_wallet"]
    seller_wallet = escrow["seller_wallet"]
    asset_id = int(escrow["asset_id"])
    
    params = algod_client.suggested_params()
    
    # 1. Clawback the asset from the buyer to the seller
    clawback_txn = transaction.AssetTransferTxn(
        sender=CREATOR_ADDR,
        sp=params,
        receiver=seller_wallet,
        amt=1,
        index=asset_id,
        revocation_target=buyer_wallet
    )
    
    # 2. Unfreeze the asset inside the seller's wallet so they can list it
    unfreeze_txn = transaction.AssetFreezeTxn(
        sender=CREATOR_ADDR,
        sp=params,
        index=asset_id,
        target=seller_wallet,
        new_freeze_state=False
    )
    
    # Group them for atomic execution
    gid = transaction.calculate_group_id([clawback_txn, unfreeze_txn])
    clawback_txn.group = gid
    unfreeze_txn.group = gid
    
    stxn1 = clawback_txn.sign(CREATOR_SK)
    stxn2 = unfreeze_txn.sign(CREATOR_SK)
    
    txid = algod_client.send_transactions([stxn1, stxn2])
    _wait_for_confirmation(txid)
    
    # 3. Update Statuses in Database (Delete escrow record upon clawback)
    supabase.table("escrows").delete().eq("id", escrow_id).execute()
    
    req = supabase.table("buy_requests").select("listing_id").eq("id", escrow["buy_request_id"]).single().execute()
    if req.data:
        listing_id = req.data["listing_id"]
        supabase.table("property_listings").update({"status": "listed"}).eq("id", listing_id).execute()
        
        # Revert Ownership to Seller
        listing = supabase.table("property_listings").select("*").eq("id", listing_id).single().execute().data
        seller = supabase.table("users").select("*").eq("wallet_address", seller_wallet).single().execute().data
        if listing and seller:
            if listing.get("flat_id"):
                supabase.table("apartment_records").update({
                    "flat_owner_wallet": seller_wallet,
                    "flat_owner_pan": seller["pan_number"],
                    "flat_owner_name": seller["full_name"]
                }).eq("flat_id", listing["flat_id"]).execute()
            elif listing.get("rtc_number"):
                supabase.table("rtc_records").update({
                    "owner_wallet": seller_wallet,
                    "owner_pan": seller["pan_number"],
                    "owner_name": seller["full_name"]
                }).eq("rtc_number", listing["rtc_number"]).execute()
        supabase.table("buy_requests").update({"status": "cancelled"}).eq("id", escrow["buy_request_id"]).execute()
