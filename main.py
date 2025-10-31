import json
import os
import time
from typing import Optional

import dotenv
import requests
from web3 import Web3
from web3._utils.events import get_event_data

dotenv.load_dotenv()


# ---------------- CONFIG ----------------
RPC_URL = os.getenv("RPC_URL", "https://rpc.gnosischain.com")
WEBHOOK_URL: Optional[str] = os.getenv("WEBHOOK_URL", None)
ADDRESS = os.getenv("ADDRESS_TO_MONITOR", "0xYourAddressHere")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL_SECONDS", 15))
CONFIRMATIONS = 1
VERBOSE = True
# ----------------------------------------

w3 = Web3(Web3.HTTPProvider(RPC_URL))
addr = Web3.to_checksum_address(ADDRESS)
addr_lower = addr.lower()

safe_print = print if VERBOSE else lambda *_, **__: None

# ERC20 Transfer event
TRANSFER_EVENT_ABI = {
    "anonymous": False,
    "inputs": [
        {"indexed": True, "name": "from", "type": "address"},
        {"indexed": True, "name": "to", "type": "address"},
        {"indexed": False, "name": "value", "type": "uint256"},
    ],
    "name": "Transfer",
    "type": "event",
}
TRANSFER_TOPIC = w3.keccak(text="Transfer(address,address,uint256)").hex()


def pad_topic_address(address: str) -> str:
    """Pad a 20-byte address into a 32-byte topic (zero-left padded)."""
    return "0x" + "00" * 12 + address.lower().replace("0x", "")


def on_token_transfer(log, event):
    """Handle detected ERC20 Transfer event."""
    data = {
        "tx_hash": log["transactionHash"].hex(),
        "token_contract": log["address"],
        "block_number": log["blockNumber"],
        "from": event["args"]["from"],
        "to": event["args"]["to"],
        "value_raw": int(event["args"]["value"]),
        "value_human": str(event["args"]["value"] / 1e18),
    }

    safe_print("=" * 60)
    safe_print("Detected token transfer involving watched address:")
    safe_print(json.dumps(data, indent=2))
    safe_print("=" * 60)

    if WEBHOOK_URL:
        try:
            payload = {
                "embeds": [
                    {
                        "title": "ERC20 Transfer Detected",
                        "color": 0x2ECC71,
                        "fields": [
                            {
                                "name": "Token",
                                "value": data["token_contract"],
                                "inline": False,
                            },
                            {"name": "From", "value": data["from"], "inline": False},
                            {"name": "To", "value": data["to"], "inline": False},
                            {
                                "name": "Value",
                                "value": data["value_human"],
                                "inline": False,
                            },
                            {
                                "name": "Tx",
                                "value": f"[View on Gnosisscan](https://gnosisscan.io/tx/{data['tx_hash']})",
                                "inline": False,
                            },
                        ],
                    }
                ]
            }
            resp = requests.post(WEBHOOK_URL, json=payload, timeout=10)
            safe_print("Webhook posted, status:", resp.status_code)
        except Exception as e:
            safe_print("Webhook POST failed:", e)


def monitor_token_transfers():
    try:
        last_block = w3.eth.block_number - CONFIRMATIONS
    except Exception as e:
        safe_print("Error fetching latest block:", e)
        return

    safe_print(f"Starting ERC20 monitor at block {last_block}")

    from_topic = pad_topic_address(addr)
    to_topic = pad_topic_address(addr)

    while True:
        try:
            latest = w3.eth.block_number - CONFIRMATIONS
            if latest > last_block:
                from_block = last_block + 1
                to_block = latest

                # Topics: [Transfer signature, from, to]
                filter_params = {
                    "fromBlock": from_block,
                    "toBlock": to_block,
                    "topics": [
                        TRANSFER_TOPIC,
                        [from_topic, None],
                        [to_topic, None],
                    ],  # noqa
                }

                logs = w3.eth.get_logs(filter_params)

                for log in logs:
                    try:
                        event = get_event_data(
                            w3.codec, TRANSFER_EVENT_ABI, log
                        )  # noqa
                        f = event["args"]["from"].lower()
                        t = event["args"]["to"].lower()
                        if f == addr_lower or t == addr_lower:
                            on_token_transfer(log, event)
                    except Exception as e:
                        safe_print("Failed to parse log:", e)

                last_block = to_block

            time.sleep(POLL_INTERVAL)

        except KeyboardInterrupt:
            safe_print("Stopped by user.")
            break
        except Exception as e:
            safe_print("Error in main loop:", e)
            time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    try:
        safe_print("Connected:", w3.is_connected())
        safe_print("Chain ID:", w3.eth.chain_id)
    except Exception as e:
        safe_print("RPC connection issue:", e)

    monitor_token_transfers()
