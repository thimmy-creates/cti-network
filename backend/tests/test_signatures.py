import pytest
from eth_account import Account
from eth_account.messages import encode_defunct
from web3 import Web3

import blockchain


def _sign(account, message):
    signed = account.sign_message(encode_defunct(text=message))
    return Web3.to_hex(signed.signature)


def test_valid_signature_recovers_signer():
    acct = Account.create()
    message = "CTI Network: erase submission #3"
    recovered = blockchain.verify_wallet_signature(acct.address, message, _sign(acct, message))
    assert recovered.lower() == acct.address.lower()


def test_signature_from_wrong_message_or_wallet_is_rejected():
    acct = Account.create()
    other = Account.create()
    sig = _sign(acct, "CTI Network: erase submission #3")

    with pytest.raises(blockchain.SignatureError):
        blockchain.verify_wallet_signature(acct.address, "CTI Network: erase submission #4", sig)

    with pytest.raises(blockchain.SignatureError):
        blockchain.verify_wallet_signature(other.address, "CTI Network: erase submission #3", sig)


@pytest.mark.parametrize("address,signature", [
    ("not-an-address", "0x1234"),
    (Account.create().address, "not-a-signature"),
    (Account.create().address, "0xdeadbeef"),
])
def test_malformed_inputs_are_rejected(address, signature):
    with pytest.raises(blockchain.SignatureError):
        blockchain.verify_wallet_signature(address, "msg", signature)
