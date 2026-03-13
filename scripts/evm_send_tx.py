#!/usr/bin/env python3
"""
Broadcast an EVM transaction (to + data + value) using a local private key.

Security:
- Private key is only read from env var; never pass it via CLI args.

Env:
- EVM_PRIVATE_KEY or PRIVATE_KEY: hex private key (with or without 0x)

Examples:
  python scripts/evm_send_tx.py --rpc https://... --to 0x... --data 0x... --value 0
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from typing import Any, Optional

from web3 import Web3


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


def _checksum_addr(w3: Web3, addr: str, field: str) -> str:
    try:
        return w3.to_checksum_address(addr)
    except Exception as e:
        _die(f"Invalid address for {field}: {addr}. Error: {e}")


def _parse_int(s: str, field: str) -> int:
    try:
        if s.startswith("0x"):
            return int(s, 16)
        return int(s)
    except Exception:
        _die(f"Invalid integer for {field}: {s}")


@dataclass(frozen=True)
class TxFee:
    gas_price: Optional[int] = None
    max_fee_per_gas: Optional[int] = None
    max_priority_fee_per_gas: Optional[int] = None


def _build_fee(w3: Web3, args: argparse.Namespace) -> TxFee:
    # If EIP-1559 values are provided, prefer them.
    if args.max_fee_per_gas is not None or args.max_priority_fee_per_gas is not None:
        max_fee = args.max_fee_per_gas
        if max_fee is None:
            # Conservative default: 2x base fee + tip
            try:
                base = w3.eth.get_block("pending")["baseFeePerGas"]
                tip = args.max_priority_fee_per_gas or w3.to_wei(1, "gwei")
                max_fee = int(base) * 2 + int(tip)
            except Exception:
                max_fee = w3.to_wei(30, "gwei")
        tip = args.max_priority_fee_per_gas
        if tip is None:
            tip = w3.to_wei(1, "gwei")
        return TxFee(max_fee_per_gas=int(max_fee), max_priority_fee_per_gas=int(tip))

    # Legacy gasPrice mode
    if args.gas_price is not None:
        return TxFee(gas_price=int(args.gas_price))
    try:
        return TxFee(gas_price=int(w3.eth.gas_price))
    except Exception:
        return TxFee(gas_price=int(w3.to_wei(5, "gwei")))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--rpc", required=True, help="EVM RPC URL")
    p.add_argument("--to", required=True, help="Transaction to address")
    p.add_argument("--data", required=True, help="Hex calldata (0x...)")
    p.add_argument("--value", default="0", help="Wei value (int or 0x...)")
    p.add_argument("--from-address", default=None, help="Optional from address sanity-check")
    p.add_argument("--chain-id", default=None, help="Optional chainId override")
    p.add_argument("--nonce", default=None, help="Optional nonce override (int)")
    p.add_argument("--gas", default=None, help="Optional gas limit override (int)")
    p.add_argument("--gas-price", dest="gas_price", default=None, help="Legacy gasPrice (wei)")
    p.add_argument("--max-fee-per-gas", default=None, help="EIP-1559 maxFeePerGas (wei)")
    p.add_argument("--max-priority-fee-per-gas", default=None, help="EIP-1559 maxPriorityFeePerGas (wei)")
    p.add_argument("--print-from", action="store_true", help="Print derived from address and exit")
    args = p.parse_args()

    w3 = Web3(Web3.HTTPProvider(args.rpc, request_kwargs={"timeout": 60}))
    if not w3.is_connected():
        _die("RPC not connected.")

    pk = _get_private_key()
    acct = w3.eth.account.from_key(pk)
    from_addr = acct.address

    if args.print_from:
        print(from_addr)
        return

    if args.from_address:
        want = _checksum_addr(w3, args.from_address, "from-address")
        if want != from_addr:
            _die(f"Private key address mismatch. derived={from_addr} expected={want}")

    to_addr = _checksum_addr(w3, args.to, "to")
    data = args.data.strip()
    if not (data.startswith("0x") and len(data) >= 2):
        _die("Invalid --data. Must be 0x-prefixed hex.")
    try:
        bytes.fromhex(data[2:])
    except ValueError:
        _die("Invalid --data hex.")

    value = _parse_int(str(args.value), "value")

    chain_id = int(w3.eth.chain_id)
    if args.chain_id is not None:
        chain_id = _parse_int(str(args.chain_id), "chain-id")

    nonce = w3.eth.get_transaction_count(from_addr, "pending")
    if args.nonce is not None:
        nonce = _parse_int(str(args.nonce), "nonce")

    fee = _build_fee(
        w3,
        argparse.Namespace(
            gas_price=_parse_int(args.gas_price, "gas-price") if args.gas_price is not None else None,
            max_fee_per_gas=_parse_int(args.max_fee_per_gas, "max-fee-per-gas") if args.max_fee_per_gas is not None else None,
            max_priority_fee_per_gas=_parse_int(args.max_priority_fee_per_gas, "max-priority-fee-per-gas")
            if args.max_priority_fee_per_gas is not None
            else None,
        ),
    )

    tx: dict[str, Any] = {
        "chainId": chain_id,
        "from": from_addr,
        "to": to_addr,
        "data": data,
        "value": int(value),
        "nonce": int(nonce),
    }

    if fee.max_fee_per_gas is not None:
        tx["maxFeePerGas"] = int(fee.max_fee_per_gas)
        tx["maxPriorityFeePerGas"] = int(fee.max_priority_fee_per_gas or 0)
    else:
        tx["gasPrice"] = int(fee.gas_price or 0)

    if args.gas is not None:
        tx["gas"] = _parse_int(str(args.gas), "gas")
    else:
        try:
            est = w3.eth.estimate_gas({k: v for k, v in tx.items() if k not in {"gas"}})
            tx["gas"] = int(est) + 50_000  # small buffer
        except Exception as e:
            _die(f"Gas estimation failed: {e}. Provide --gas explicitly.")

    signed = w3.eth.account.sign_transaction(tx, private_key=pk)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    print(tx_hash.hex())


if __name__ == "__main__":
    main()

