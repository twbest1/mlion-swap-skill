#!/usr/bin/env python3
"""
Check ERC20 allowance and (optionally) send an approve tx.

Env:
- EVM_PRIVATE_KEY or PRIVATE_KEY: hex private key (with or without 0x)

Examples:
  python scripts/erc20_allowance_approve.py \
    --rpc https://... \
    --token 0xToken \
    --owner 0xYourAddr \
    --spender 0xSpender \
    --amount 1000000000000000000 \
    --send-approve
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Optional

from web3 import Web3


ERC20_ABI: list[dict[str, Any]] = [
    {
        "constant": True,
        "inputs": [{"name": "owner", "type": "address"}, {"name": "spender", "type": "address"}],
        "name": "allowance",
        "outputs": [{"name": "", "type": "uint256"}],
        "payable": False,
        "stateMutability": "view",
        "type": "function",
    },
    {
        "constant": False,
        "inputs": [{"name": "spender", "type": "address"}, {"name": "amount", "type": "uint256"}],
        "name": "approve",
        "outputs": [{"name": "", "type": "bool"}],
        "payable": False,
        "stateMutability": "nonpayable",
        "type": "function",
    },
]


def _die(msg: str, code: int = 2) -> "NoReturn":  # type: ignore[name-defined]
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def _get_private_key() -> str:
    pk = os.environ.get("EVM_PRIVATE_KEY") or os.environ.get("PRIVATE_KEY")
    if not pk:
        _die("Missing private key env var. Set EVM_PRIVATE_KEY (preferred) or PRIVATE_KEY.")
    pk = pk.strip()
    if pk.startswith("0x"):
        pk = pk[2:]
    if len(pk) != 64:
        _die("Invalid private key length. Expected 32-byte hex (64 chars).")
    try:
        bytes.fromhex(pk)
    except ValueError:
        _die("Invalid private key hex.")
    return "0x" + pk


def _checksum(w3: Web3, addr: str, field: str) -> str:
    try:
        return w3.to_checksum_address(addr)
    except Exception as e:
        _die(f"Invalid {field} address: {addr}. Error: {e}")


def _parse_int(s: str, field: str) -> int:
    try:
        if s.startswith("0x"):
            return int(s, 16)
        return int(s)
    except Exception:
        _die(f"Invalid integer for {field}: {s}")


def _build_fees(w3: Web3, mode: str, gas_price: Optional[int]) -> dict[str, int]:
    if mode == "legacy":
        gp = gas_price if gas_price is not None else int(w3.eth.gas_price)
        return {"gasPrice": int(gp)}

    # eip1559
    try:
        base = int(w3.eth.get_block("pending")["baseFeePerGas"])
    except Exception:
        base = int(w3.to_wei(10, "gwei"))
    tip = int(w3.to_wei(1, "gwei"))
    return {"maxFeePerGas": base * 2 + tip, "maxPriorityFeePerGas": tip}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--rpc", required=True)
    p.add_argument("--token", required=True)
    p.add_argument("--owner", required=True)
    p.add_argument("--spender", required=True)
    p.add_argument("--amount", required=True, help="required allowance (wei int or 0x...)")
    p.add_argument("--approve-amount", default=None, help="approve amount; default=amount, or use --approve-max")
    p.add_argument("--approve-max", action="store_true", help="approve uint256 max")
    p.add_argument("--send-approve", action="store_true", help="if allowance < amount, actually send approve tx")
    p.add_argument("--gas", default=None, help="optional gas limit override")
    p.add_argument("--fee-mode", choices=["eip1559", "legacy"], default="eip1559")
    p.add_argument("--gas-price", default=None, help="legacy gasPrice (wei)")
    args = p.parse_args()

    w3 = Web3(Web3.HTTPProvider(args.rpc, request_kwargs={"timeout": 60}))
    if not w3.is_connected():
        _die("RPC not connected.")

    token = _checksum(w3, args.token, "token")
    owner = _checksum(w3, args.owner, "owner")
    spender = _checksum(w3, args.spender, "spender")
    need = _parse_int(str(args.amount), "amount")

    contract = w3.eth.contract(address=token, abi=ERC20_ABI)
    current = int(contract.functions.allowance(owner, spender).call())
    print(f"allowance={current}")

    if current >= need:
        print("ok")
        return

    if not args.send_approve:
        print("needs_approve")
        raise SystemExit(3)

    pk = _get_private_key()
    acct = w3.eth.account.from_key(pk)
    if acct.address != owner:
        _die(f"Private key address mismatch. derived={acct.address} expected={owner}")

    approve_amt: int
    if args.approve_max:
        approve_amt = (1 << 256) - 1
    elif args.approve_amount is not None:
        approve_amt = _parse_int(str(args.approve_amount), "approve-amount")
    else:
        approve_amt = need

    nonce = w3.eth.get_transaction_count(owner, "pending")
    base_tx: dict[str, Any] = {
        "from": owner,
        "nonce": int(nonce),
        "chainId": int(w3.eth.chain_id),
    }
    base_tx.update(_build_fees(w3, args.fee_mode, _parse_int(args.gas_price, "gas-price") if args.gas_price else None))

    tx = contract.functions.approve(spender, approve_amt).build_transaction(base_tx)

    if args.gas is not None:
        tx["gas"] = _parse_int(str(args.gas), "gas")
    else:
        try:
            est = w3.eth.estimate_gas(tx)
            tx["gas"] = int(est) + 20_000
        except Exception as e:
            _die(f"Gas estimation failed for approve: {e}. Provide --gas.")

    signed = w3.eth.account.sign_transaction(tx, private_key=pk)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    print(tx_hash.hex())


if __name__ == "__main__":
    main()

