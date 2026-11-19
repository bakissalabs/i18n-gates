package com.acme.core

/** The errors the server names. */
object ServerError {
    const val BUDGET_CLOSED = "BUDGET_CLOSED" // closed budget
    const val CONFLICT = "CONFLICT"
    const val DUPLICATE_NAME: String = "duplicate name"
    const val RECEIPT_INVALID = "RECEIPT_INVALID"
    const val RATE_LIMITED = "RATE_LIMITED"
    const val QUOTA_REACHED = "QUOTA_REACHED"
    const val READ_ONLY = "READ_ONLY"
    const val CURRENCY_LOCKED = "CURRENCY_LOCKED"
    const val UPDATE_REQUIRED = "UPDATE_REQUIRED"
    const val OFFLINE = "OFFLINE"
    // const val REMOVED = "REMOVED_CODE"
    val label = "NOT_CONST"
}
