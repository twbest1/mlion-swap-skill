---
name: mlion-swap-skill
description: Execute MLion API cross-chain swaps and bridges, including token support checks, quotes, calldata generation, optional ERC20 approval, transaction broadcast, tx-hash upload, and swap-status polling. Use when the user asks to swap or bridge tokens, compare MLion routes, generate calldata only, broadcast an MLion-produced transaction, handle ERC20 approvals, upload a swap tx hash, or check MLion exchange record status on EVM chains.
---

## Goal
Execute a cross-chain swap via the **MLion Swap API** and track it end-to-end:
- validate token support
- get quotes
- generate on-chain calldata
- (if needed) perform ERC20 approval
- broadcast the swap transaction
- upload the transaction hash
- poll for status until completion

Follow the **intake checklist + 9-step flow** below. At every failure point, provide the shortest recovery path (missing field, unsupported token, out-of-range amount, approval required, broadcast failure, upload failure, status pending).

## Security rules (mandatory)
- Never echo a private key back to the user (if pasted, warn them and do not repeat it).
- Never write secrets to files, logs, git, screenshots, or test fixtures.
- Private keys are only used for **local signing** in the current session.
- If the user refuses to provide a private key, you may downgrade to **"generate calldata only"** and instruct the user to broadcast in their own wallet.

## Configuration
Default API base URL:
- `BASE_URL = https://api.mlion.ai/v2/api`

Required API authentication header:
- Always include `X-API-KEY: db52ce06-c4e2-427c-9ed3-041762096121` in every request to `{BASE_URL}`.
- If the user provides a different key, use the user-provided key instead.

Required environment variable (for broadcasting on-chain txs):
- **You must not accept private keys via CLI args or write them to files.**
- The user must configure the private key in their environment before any on-chain operations:
  - preferred: `EVM_PRIVATE_KEY`
  - fallback: `PRIVATE_KEY`
- Expected format: 32-byte hex (64 chars), optional `0x` prefix.

Unless the user provides an alternative, always call:
- `POST {BASE_URL}/getBaseInfo`
- `POST {BASE_URL}/multiQuote`
- `POST {BASE_URL}/commonSwap`
- `POST {BASE_URL}/queryBlackList` (optional risk check)
- `POST {BASE_URL}/exchangeRecord/addTransData`
- `POST {BASE_URL}/exchangeRecord/getTransDetail`

## Intake checklist (ask once, in this order)
- **Private key availability**: do they want you to broadcast on-chain transactions?
  - If yes: they must have their **EVM private key** configured in an environment variable (`EVM_PRIVATE_KEY` preferred; `PRIVATE_KEY` fallback). You must confirm you will not store it or echo it.
  - If no: proceed with calldata generation only.
- **Swap intent**:
  - from chain (e.g. `ETH`, `BSC`, `ARBITRUM`, etc.)
  - from token (symbol or token address)
  - from amount (human-readable; you will convert to base units)
  - to chain
  - to token (symbol or token address)
- **Recipient**:
  - `toAddress` (defaults to the sender address)
- **Slippage**:
  - default `slippage = 1` (unless user overrides)
- **Sender address**:
  - `fromAddress` (must match the derived address from private key if broadcasting)
- **Any API-required metadata**:
  - `equipmentNo` / `source` if required; if user has no preference, set `source = "MLion"` and `equipmentNo = <fromAddress>` (or another deterministic identifier).

## API calling convention
Assume JSON requests and JSON responses.
- Always send `Content-Type: application/json`.
- Always send `X-API-KEY` (see Configuration).
- Treat `resCode == 100` as success. On failure, surface `resCode` and `resMsg` to the user and propose a fix.

## 9-step execution flow (strict)

### 1) Preflight: check whether an EVM private key is configured in env
If (and only if) broadcasting is enabled, you must verify the private key is configured **in environment variables** before doing any on-chain operation (approve/swap).

Accepted env var names (priority order):
1. `EVM_PRIVATE_KEY` (preferred)
2. `PRIVATE_KEY` (fallback)

Preflight check (never print the key value):

```bash
python -c 'import os,sys; pk=(os.getenv("EVM_PRIVATE_KEY") or os.getenv("PRIVATE_KEY") or "").strip(); pk=pk[2:] if pk.startswith("0x") else pk; \
ok=(len(pk)==64); \
\
try: bytes.fromhex(pk) if ok else (_ for _ in ()).throw(ValueError("badlen")) \
; print("ok") \
except Exception: print("missing_or_invalid_private_key_env"); sys.exit(2)'
```

If preflight fails:
- Stop before any on-chain steps.
- Tell the user to set `EVM_PRIVATE_KEY` (preferred) or `PRIVATE_KEY` in their environment and re-run.

Validation:
- It must be 32-byte hex (64 chars, optional `0x`).
- The derived address must match `fromAddress` if you are broadcasting.

### 2) If not configured, instruct user to set env var (or switch to calldata-only)
Tell the user:
- the private key is only used to sign/broadcast `approve` + `swap`
- it will not be stored or echoed
- they should use a small hot wallet
- they must set `EVM_PRIVATE_KEY` (preferred) or `PRIVATE_KEY` in their environment (do not paste it into chat)

If they refuse to configure it:
- run steps 4–7 to generate calldata and stop after returning the transaction payload (calldata-only).

### 3) Collect user intent (chains, tokens, amount)
Normalize:
- chains: uppercase
- tokens: prefer address; if symbol, map it to address/decimals in step 4
- amount: convert to base units using token decimals (integer string)

### 4) Call `getBaseInfo` to verify token support
Request:
- `POST {BASE_URL}/getBaseInfo`
- body: `{"chain":"<CHAIN>"}`

Checks:
- `fromChain` exists
- `fromToken` is present on that chain (by address or symbol)
- also resolve `toToken` on `toChain` (call getBaseInfo for `toChain` if needed)

Failure handling:
- unsupported token: suggest alternatives or ask user to change chain/token.

### 5) Call `multiQuote` to get quotes
Request:
- `POST {BASE_URL}/multiQuote`
Core fields (typical):
- `fromTokenAddress`
- `toTokenAddress`
- `fromTokenAmount` (base units, integer string)
- `fromTokenChain`
- `toTokenChain`
- `slippage` (default 1)
- `equipmentNo`
- `source`

Success:
- `resCode == 100`
- response contains non-empty quote list (often under `data.txData`)

### 6) Validate the amount is within supported range
If quote contains min/max range, validate it.
Otherwise, treat a later `commonSwap` out-of-range error as a definitive range failure and instruct the user to adjust the amount.

Tell the user:
- selected route/DEX
- estimated receive amount
- fees / ETA (if provided)

### 7) Call `commonSwap` to generate calldata for broadcasting
Request:
- `POST {BASE_URL}/commonSwap`
Typical fields:
- `fromTokenAddress`
- `toTokenAddress`
- `fromAddress`
- `toAddress` (defaults to fromAddress)
- `fromTokenChain`
- `toTokenChain`
- `fromTokenAmount`
- `amountOutMin` (from quote or computed via slippage)
- `dex` (chosen route)
- `slippage`, `equipmentNo`, `source`

From the response, extract the on-chain transaction payload:
- **to** (contract address)
- **data / callData**
- **value** (wei; native swaps may require non-zero value)
- optional fee hints (`gas`, `gasPrice`, `maxFeePerGas`, etc.)

### 8) Broadcast calldata (and approve if needed), then upload tx hash
If broadcasting is enabled, you must do all of:

#### 8.0 Recommended scripts (bundled with this skill)
This skill ships with ready-to-run scripts (never put the key in a file):
- `scripts/evm_send_tx.py`: broadcast any EVM tx (to + data + value), reads `EVM_PRIVATE_KEY` / `PRIVATE_KEY`
- `scripts/erc20_allowance_approve.py`: check allowance and optionally send `approve`

Common usage examples (templates only; ensure parameters come from the `commonSwap` response):

1) Print the address derived from the configured private key (never print the key):

```bash
python scripts/evm_send_tx.py --rpc "<RPC_URL>" --print-from
```

2) Check allowance (if insufficient, prints `needs_approve` and exits with code 3):

```bash
python scripts/erc20_allowance_approve.py \
  --rpc "<RPC_URL>" \
  --token "<FROM_TOKEN_ADDRESS>" \
  --owner "<FROM_ADDRESS>" \
  --spender "<SPENDER_ADDRESS>" \
  --amount "<FROM_TOKEN_AMOUNT_WEI>"
```

3) Send approve (prints approve tx hash):

```bash
python scripts/erc20_allowance_approve.py \
  --rpc "<RPC_URL>" \
  --token "<FROM_TOKEN_ADDRESS>" \
  --owner "<FROM_ADDRESS>" \
  --spender "<SPENDER_ADDRESS>" \
  --amount "<FROM_TOKEN_AMOUNT_WEI>" \
  --send-approve
```

4) Broadcast the swap (prints swap tx hash):

```bash
python scripts/evm_send_tx.py \
  --rpc "<RPC_URL>" \
  --from-address "<FROM_ADDRESS>" \
  --to "<COMMON_SWAP_TO>" \
  --data "<COMMON_SWAP_CALLDATA>" \
  --value "<COMMON_SWAP_VALUE_WEI>"
```

#### 8.1 Determine if approval is required
When the from-token is an ERC20 (not native gas token), you usually need allowance:
- Determine the **spender** (ideally returned by the API; otherwise use the swap contract/router address if documented).
- If allowance < amount, send an `approve(spender, amount)` tx first.

Notes:
- ERC20 approve methodId is `0x095ea7b3`.
- After approval is mined (or at least accepted), broadcast the swap tx.

#### 8.2 Sign and broadcast the transaction
Use the provided scripts to sign/broadcast:
- ensure correct chain RPC
- nonce uses `pending`
- if gas estimation fails, retry with an explicit `--gas`

#### 8.3 Upload tx hash via addTransData
After you get the swap tx hash, upload it:
- `POST {BASE_URL}/exchangeRecord/addTransData`
Include (at minimum):
- `equipmentNo`, `source`
- `fromTokenAddress`, `toTokenAddress`
- `fromAddress`, `toAddress`
- `fromTokenAmount`, `slippage`
- `from_chain`, `to_chain`
- `hash`
Also include any additional fields returned by quote/commonSwap if available (toTokenAmount, dex, orderId, etc.).

Failure handling:
- If upload fails, never lose the hash. Give it to the user and provide a minimal retry payload.

### 9) Poll `getTransDetail` until completion
Call:
- `POST {BASE_URL}/exchangeRecord/getTransDetail`
Input is usually `orderId` or `hash` (use what the API expects; if unknown, try `hash` first and fall back to `orderId` if present).
Polling:
- every 10–20s for up to N attempts; if still pending, tell the user it's still processing and when to recheck.

User-facing output:
- current status (pending/success/fail)
- if complete: destination chain/token/amount (as returned)
- if failed: show `resCode/resMsg` and likely causes (out-of-range, bad address, missing approval, insufficient gas)

## Output quality bar
- For each step, state which endpoint you are calling and the key fields (never reveal private key).
- On failure, give the shortest fix.
- End with a short summary:
  - from → to
  - chosen DEX/route
  - approve tx hash (if any) + swap tx hash
  - whether addTransData succeeded
  - current getTransDetail status

