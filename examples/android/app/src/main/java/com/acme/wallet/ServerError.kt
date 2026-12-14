package com.acme.wallet

/** The error codes the Acme Wallet server returns. */
object ServerError {
    const val CARD_DECLINED = "card_declined"
    const val INSUFFICIENT_FUNDS = "insufficient_funds"
    const val RATE_LIMITED = "rate_limited"
}
