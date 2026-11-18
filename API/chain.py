"""The link between the wallet and the FinNova Bank smart contract (Lab 11 DApp).

Money can move both ways between a EUR wallet and the contract on the local
Ganache chain:

- Wallet -> blockchain: the wallet is debited in EUR, and the FinNova operator
  account calls transfer(customerAddress, amount) in the contract, so the ETH
  shows up in the customer's balance in the DApp.
- Blockchain -> wallet: the customer calls transfer(operator, amount) in the
  contract with MetaMask and gives us the transaction hash. We read the
  Transferred event from the chain, check it, and credit the wallet in EUR.

The operator account is a normal Ganache account (account 9 of the
deterministic Ganache wallet). It keeps a float inside the contract and tops
it up from its own ETH when the float runs low.

There are two chains with the same interface, the same idea as gateway.py:

- LocalChain: a real node over JSON-RPC (Ganache), with web3.py.
- FakeChain: a small in-memory chain for the tests, so pytest needs no node.

The interface that app.py uses:

    info()                    -> {"network", "chainId", "contract", "operator", "rpcUrl"}
    balance_of(address)       -> the address's balance inside the contract, in wei
    send_to(address, wei)     -> hash of the operator's transfer(address, wei)
    find_payment(tx_hash)     -> {"txHash", "from", "to", "amountWei", "blockNumber", "timestamp"}
                                 of a Transferred event to the operator in that transaction
                                 (timestamp: the block time, unix seconds)
    incoming(from_address)    -> list of the same dicts: every transfer from that address
                                 to the operator

Every call can raise ChainUnavailable (no node, or no contract deployed) or
ChainError (the node answered, but the transaction is not what we expected).
"""

import json
import os
import secrets
import threading
import time
from decimal import ROUND_DOWN, Decimal, InvalidOperation

HERE = os.path.dirname(os.path.abspath(__file__))
# written by "npm run deploy" in Blockchain/dapp, one entry per chain ID
DEPLOYMENT_FILE = os.path.join(HERE, "..", "Blockchain", "dapp", "public", "deployment.json")

DEFAULT_RPC = "http://127.0.0.1:8545"
DEFAULT_CHAIN_ID = 1337
# Account 9 of the deterministic Ganache wallet ("myth like bonus ..."). It is a
# public test key that everyone with Ganache has: never use it on a real network.
GANACHE_OPERATOR_KEY = "0xb0057716d5917badaf911b193b12b910811c1497b5bada8d7711f758981c3773"
GANACHE_OPERATOR = "0x1dF62f291b2E969fB0849d99D9Ce41e2F137006e"

WEI_PER_ETH = 10 ** 18
# when the operator's float in the contract is too low, it deposits at least this much
FLOAT_TOPUP_WEI = 10 * WEI_PER_ETH

# only the parts of the FinNovaBank ABI that the API needs
BANK_ABI = [
    {"type": "function", "name": "deposit", "stateMutability": "payable", "inputs": [], "outputs": []},
    {"type": "function", "name": "transfer", "stateMutability": "nonpayable",
     "inputs": [{"name": "to", "type": "address"}, {"name": "amount", "type": "uint256"}], "outputs": []},
    {"type": "function", "name": "balanceOf", "stateMutability": "view",
     "inputs": [{"name": "account", "type": "address"}], "outputs": [{"name": "", "type": "uint256"}]},
    {"type": "event", "name": "Transferred", "anonymous": False,
     "inputs": [{"name": "from", "type": "address", "indexed": True},
                {"name": "to", "type": "address", "indexed": True},
                {"name": "amount", "type": "uint256", "indexed": False}]},
]


class ChainUnavailable(Exception):
    """The chain cannot be used right now (node not running, contract not deployed)."""


class ChainError(Exception):
    """The chain answered, but not what we need. code is the API error code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# Helpers that do not need a node
# ---------------------------------------------------------------------------

def checksum(address):
    """0xabc... in the checksum form, or ValueError if it is not an address."""
    from eth_utils import is_address, to_checksum_address
    if not isinstance(address, str) or not is_address(address):
        raise ValueError("not an Ethereum address")
    return to_checksum_address(address)


def link_message(wallet_id, address, nonce, expires_at):
    """The text the customer signs in MetaMask to prove that they own the address."""
    return (f"FinNova Wallet: link this address to wallet {wallet_id}.\n\n"
            f"Address: {address}\n"
            f"Nonce: {nonce}\n"
            f"Valid until: {expires_at}\n\n"
            f"Signing this message does not send a transaction and costs no gas.")


def new_nonce():
    return secrets.token_hex(8)


def recover_signer(message, signature):
    """The address that signed the message with personal_sign, or None."""
    from eth_account import Account
    from eth_account.messages import encode_defunct
    try:
        return Account.recover_message(encode_defunct(text=message), signature=signature)
    except Exception:   # a broken signature raises different errors, all mean "not valid"
        return None


def rate_from_env():
    """How many EUR one ETH is worth in this demo (fixed, no market price)."""
    text = os.environ.get("FINNOVA_ETH_EUR_RATE", "2000")
    try:
        rate = Decimal(text)
    except InvalidOperation:
        raise RuntimeError(f"FINNOVA_ETH_EUR_RATE is not a number: {text}")
    if rate <= 0:
        raise RuntimeError("FINNOVA_ETH_EUR_RATE must be above 0")
    return rate


def cents_to_wei(cents, rate):
    # cents / 100 EUR / rate EUR per ETH * 10^18 wei per ETH, rounded down to whole wei
    return int((Decimal(cents) * WEI_PER_ETH / (rate * 100)).to_integral_value(ROUND_DOWN))


def wei_to_cents(wei, rate):
    # rounded down: the customer never gets more EUR than the ETH is worth
    return int((Decimal(wei) * rate * 100 / WEI_PER_ETH).to_integral_value(ROUND_DOWN))


def format_eth(wei):
    """1500000000000000 -> "0.0015" (no trailing zeros, at least one decimal)."""
    text = f"{Decimal(wei) / WEI_PER_ETH:.18f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def parse_eth(text):
    """"0.0015" -> 1500000000000000 wei. ValueError if it is not an amount above 0."""
    if not isinstance(text, str):
        raise ValueError("must be a string like \"0.01\"")
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        raise ValueError("must be a number like \"0.01\"")
    if not value.is_finite() or value <= 0 or value.as_tuple().exponent < -18:
        raise ValueError("must be above 0 with at most 18 decimals")
    return int(value * WEI_PER_ETH)


def from_env():
    """The chain to use, or None if it is switched off (FINNOVA_CHAIN=off).
    Settings: FINNOVA_CHAIN_RPC, FINNOVA_CHAIN_ID, FINNOVA_BANK_CONTRACT and
    FINNOVA_CHAIN_OPERATOR_KEY (the defaults fit "npm run chain" in Blockchain/dapp)."""
    # on by default in development, off in production (there is no Ganache in the cloud)
    default = "off" if os.environ.get("FINNOVA_ENV", "development") == "production" else "on"
    if os.environ.get("FINNOVA_CHAIN", default).lower() in ("off", "0", "false", "no"):
        return None
    return LocalChain(
        rpc_url=os.environ.get("FINNOVA_CHAIN_RPC", DEFAULT_RPC),
        chain_id=int(os.environ.get("FINNOVA_CHAIN_ID", DEFAULT_CHAIN_ID)),
        contract=os.environ.get("FINNOVA_BANK_CONTRACT"),
        operator_key=os.environ.get("FINNOVA_CHAIN_OPERATOR_KEY", GANACHE_OPERATOR_KEY),
    )


def uses_demo_key():
    return os.environ.get("FINNOVA_CHAIN_OPERATOR_KEY", GANACHE_OPERATOR_KEY) == GANACHE_OPERATOR_KEY


# ---------------------------------------------------------------------------
# Real node (Ganache)
# ---------------------------------------------------------------------------

class LocalChain:
    def __init__(self, rpc_url, chain_id, contract=None, operator_key=GANACHE_OPERATOR_KEY):
        from eth_account import Account
        self.rpc_url = rpc_url
        self.chain_id = chain_id
        self._contract_address = contract
        self._operator = Account.from_key(operator_key)
        self.operator = self._operator.address
        self._w3 = None
        # one operator transaction at a time, so two requests do not use the same nonce
        self._send_lock = threading.Lock()

    # -- connection -----------------------------------------------------------

    def _web3(self):
        if self._w3 is None:
            from web3 import Web3
            self._w3 = Web3(Web3.HTTPProvider(self.rpc_url, request_kwargs={"timeout": 10}))
        return self._w3

    def contract_address(self):
        """From FINNOVA_BANK_CONTRACT, or else from the DApp's deployment.json.
        The file is read every time, so the API can start before the contract is deployed."""
        if self._contract_address:
            return checksum(self._contract_address)
        try:
            with open(DEPLOYMENT_FILE, encoding="utf-8") as f:
                entry = json.load(f).get(str(self.chain_id))
        except (OSError, ValueError):
            entry = None
        if not entry or not entry.get("address"):
            raise ChainUnavailable("The FinNova Bank contract is not deployed yet "
                                   "(run: cd Blockchain/dapp && npm run chain, then npm run deploy)")
        return checksum(entry["address"])

    def _bank(self):
        w3 = self._web3()
        address = self.contract_address()
        try:
            node_chain = w3.eth.chain_id
            code = w3.eth.get_code(address)
        except Exception:
            raise ChainUnavailable(f"The blockchain node at {self.rpc_url} cannot be reached "
                                   "(run: cd Blockchain/dapp && npm run chain)")
        if node_chain != self.chain_id:
            raise ChainUnavailable(f"The node at {self.rpc_url} is chain {node_chain}, expected {self.chain_id}")
        if len(code) == 0:
            raise ChainUnavailable(f"There is no contract at {address} on this chain "
                                   "(the chain was reset: run npm run deploy again)")
        return w3.eth.contract(address=address, abi=BANK_ABI)

    def _call(self, fn):
        try:
            return fn()
        except (ChainUnavailable, ChainError):
            raise
        except Exception as e:
            raise ChainUnavailable(f"The blockchain call failed: {e}")

    # -- interface ------------------------------------------------------------

    def info(self):
        bank = self._bank()
        return {"network": "Ganache Local" if self.chain_id == DEFAULT_CHAIN_ID else f"Chain {self.chain_id}",
                "chainId": self.chain_id, "contract": bank.address, "operator": self.operator,
                "rpcUrl": self.rpc_url}

    def balance_of(self, address):
        bank = self._bank()
        return self._call(lambda: bank.functions.balanceOf(checksum(address)).call())

    def send_to(self, address, wei):
        bank = self._bank()
        to = checksum(address)
        with self._send_lock:
            def run():
                # keep a float in the contract: deposit from the operator's own ETH when it is low
                float_wei = bank.functions.balanceOf(self.operator).call()
                if float_wei < wei:
                    topup = max(wei - float_wei, FLOAT_TOPUP_WEI)
                    if self._web3().eth.get_balance(self.operator) <= topup:
                        raise ChainError("OPERATOR_FUNDS_LOW",
                                         "The FinNova operator account does not have enough ETH")
                    self._transact(bank.functions.deposit(), value=topup)
                return self._transact(bank.functions.transfer(to, wei))
            return self._call(run)

    def _transact(self, function, value=0):
        w3 = self._web3()
        tx = function.build_transaction({
            "from": self.operator,
            "value": value,
            "nonce": w3.eth.get_transaction_count(self.operator, "pending"),
            "chainId": self.chain_id,
        })
        signed = self._operator.sign_transaction(tx)
        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=30)
        if receipt["status"] != 1:
            raise ChainError("CHAIN_TX_FAILED", f"The transaction {tx_hash.to_0x_hex()} was reverted")
        return tx_hash.to_0x_hex()

    def find_payment(self, tx_hash):
        bank = self._bank()
        w3 = self._web3()

        def run():
            from web3.exceptions import TransactionNotFound
            try:
                receipt = w3.eth.get_transaction_receipt(tx_hash)
            except TransactionNotFound:
                raise ChainError("CHAIN_TX_NOT_FOUND", f"There is no mined transaction {tx_hash} on this chain")
            if receipt["status"] != 1:
                raise ChainError("CHAIN_TX_FAILED", "This transaction failed on the chain, no ETH moved")
            if receipt["to"] is None or checksum(receipt["to"]) != bank.address:
                raise ChainError("NOT_A_BANK_TRANSFER", "This transaction is not a call of the FinNova Bank contract")
            for event in bank.events.Transferred().process_receipt(receipt, errors=_discard()):
                if event["address"] == bank.address and event["args"]["to"] == self.operator:
                    return self._payment(event)
            raise ChainError("NOT_A_BANK_TRANSFER", "This transaction is not a transfer to the FinNova operator")
        return self._call(run)

    def incoming(self, from_address):
        bank = self._bank()

        def run():
            logs = bank.events.Transferred().get_logs(
                from_block=0, argument_filters={"from": checksum(from_address), "to": self.operator})
            return [self._payment(e) for e in logs]
        return self._call(run)

    def _payment(self, event):
        block = self._web3().eth.get_block(event["blockNumber"])
        return {"txHash": event["transactionHash"].to_0x_hex(), "from": event["args"]["from"],
                "to": event["args"]["to"], "amountWei": int(event["args"]["amount"]),
                "blockNumber": event["blockNumber"], "timestamp": int(block["timestamp"])}


def _discard():
    from web3.logs import DISCARD
    return DISCARD


# ---------------------------------------------------------------------------
# In-memory chain for the tests
# ---------------------------------------------------------------------------

class FakeChain:
    """Behaves like LocalChain with the contract deployed: balances inside the
    contract and a list of Transferred events. pay() is what the customer does
    in MetaMask."""

    def __init__(self, operator=GANACHE_OPERATOR, contract="0xe78A0F7E598Cc8b0Bb87894B0F60dD2a88d6a8Ab"):
        self.operator = checksum(operator)
        self.contract = checksum(contract)
        self.balances = {}
        self.transfers = []        # the Transferred events, in order
        self.available = True      # False: like a stopped Ganache
        self.fail_next_send = False

    def _check(self):
        if not self.available:
            raise ChainUnavailable("The blockchain node at http://127.0.0.1:8545 cannot be reached")

    def _move(self, sender, to, wei):
        sender, to = checksum(sender), checksum(to)
        tx_hash = "0x" + secrets.token_hex(32)
        self.balances[sender] = self.balances.get(sender, 0) - wei
        self.balances[to] = self.balances.get(to, 0) + wei
        self.transfers.append({"txHash": tx_hash, "from": sender, "to": to, "amountWei": wei,
                               "blockNumber": len(self.transfers) + 1, "timestamp": int(time.time())})
        return tx_hash

    def info(self):
        self._check()
        return {"network": "Ganache Local", "chainId": DEFAULT_CHAIN_ID, "contract": self.contract,
                "operator": self.operator, "rpcUrl": DEFAULT_RPC}

    def balance_of(self, address):
        self._check()
        return self.balances.get(checksum(address), 0)

    def send_to(self, address, wei):
        self._check()
        if self.fail_next_send:
            self.fail_next_send = False
            raise ChainError("CHAIN_TX_FAILED", "The transaction was reverted")
        return self._move(self.operator, address, wei)

    def pay(self, sender, wei, to=None):
        """The customer's transfer(operator, wei) from MetaMask. Returns the tx hash."""
        self.balances.setdefault(checksum(sender), wei)
        return self._move(sender, to or self.operator, wei)

    def find_payment(self, tx_hash):
        self._check()
        for t in self.transfers:
            if t["txHash"] == tx_hash.lower():
                if t["to"] != self.operator:
                    raise ChainError("NOT_A_BANK_TRANSFER",
                                     "This transaction is not a transfer to the FinNova operator")
                return dict(t)
        raise ChainError("CHAIN_TX_NOT_FOUND", f"There is no mined transaction {tx_hash} on this chain")

    def incoming(self, from_address):
        self._check()
        sender = checksum(from_address)
        return [dict(t) for t in self.transfers if t["from"] == sender and t["to"] == self.operator]
