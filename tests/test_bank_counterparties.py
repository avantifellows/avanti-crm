"""Our banks are counterparties, never donors (bank_counterparties.py)."""
import pytest

import bank_counterparties as bc
import org_config


@pytest.fixture(autouse=True)
def _banks():
    with org_config.override(
            bank_domains=["bank.example"],
            bank_addresses=["rm@csr-bank.example", "Kyc.Desk@csr-bank.example"],
            our_bank_domains=["bank.example", "csr-bank.example"]):
        yield


def test_bank_only_domain_and_subdomains_are_the_bank():
    assert bc.is_bank("alerts@bank.example")
    assert bc.is_bank("offers@mail.bank.example")


def test_named_banker_on_shared_domain_is_the_bank():
    assert bc.is_bank("rm@csr-bank.example")
    assert bc.is_bank("kyc.desk@CSR-bank.example")      # case-insensitive


def test_donor_side_of_shared_domain_is_not_the_bank():
    assert not bc.is_bank("csr.lead@csr-bank.example")
    assert bc.on_our_bank_domain("csr.lead@csr-bank.example")


def test_lookalike_domain_is_not_matched():
    assert not bc.is_bank("x@notbank.example")
    assert not bc.on_our_bank_domain("x@notbank.example")


def test_blank_and_malformed_input():
    for v in ("", None, "no-at-sign"):
        assert not bc.is_bank(v)
        assert not bc.on_our_bank_domain(v)


def test_unconfigured_means_no_banks():
    with org_config.override(bank_domains=[], bank_addresses=[], our_bank_domains=[]):
        assert not bc.is_bank("alerts@bank.example")
        assert not bc.on_our_bank_domain("alerts@bank.example")
