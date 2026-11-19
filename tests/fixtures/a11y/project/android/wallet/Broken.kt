// A file the tokenizer cannot read is reported where it breaks, and checked no further.
package com.example.wallet

fun broken() { // expect: G001
    Text(String.format("%d", 1), maxLines = 1)
